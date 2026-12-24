// A simulated SAP GUI with the object model of SAP GUI Scripting, for tests without an SAP system.
// It knows SE16N, and any other transaction as a set of pages that the test describes (see tests/world.py).
// Written in C# 5, so that Windows PowerShell 5.1 can compile it.
using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text.RegularExpressions;

namespace StandIn
{
    static class D
    {
        public static object Get(IDictionary d, string key) { return d != null && d.Contains(key) ? d[key] : null; }
        public static string Str(IDictionary d, string key) { return Convert.ToString(Get(d, key), CultureInfo.InvariantCulture) ?? ""; }
        public static bool Bool(IDictionary d, string key, bool otherwise) { object v = Get(d, key); return v == null ? otherwise : Convert.ToBoolean(v); }
        public static int Int(IDictionary d, string key, int otherwise) { object v = Get(d, key); return v == null ? otherwise : Convert.ToInt32(v); }
        public static IDictionary Dict(IDictionary d, string key) { return Get(d, key) as IDictionary ?? new Hashtable(); }
        public static IList List(IDictionary d, string key) { return Get(d, key) as IList ?? new object[0]; }
        public static List<string> Names(IDictionary d, string key) { return List(d, key).Cast<object>().Select(o => Convert.ToString(o)).ToList(); }
    }

    public static class Running
    {
        [DllImport("ole32.dll")] private static extern int GetRunningObjectTable(int reserved, out IRunningObjectTable table);
        [DllImport("ole32.dll", CharSet = CharSet.Unicode)] private static extern int CreateFileMoniker(string path, out IMoniker moniker);
        private static IRunningObjectTable Table() { IRunningObjectTable t; Marshal.ThrowExceptionForHR(GetRunningObjectTable(0, out t)); return t; }
        public static int Add(string name, object what) { IMoniker m; Marshal.ThrowExceptionForHR(CreateFileMoniker(name, out m)); return Table().Register(1, what, m); }
        public static void Remove(int place) { Table().Revoke(place); }
    }

    // What some versions of SAP GUI do differently. A test switches it on in its world.
    static class Quirks { public static bool OnlyItem, TextOnlyChoices, PopupBlocks; }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class Collection : IEnumerable
    {
        private readonly List<object> items;
        internal Collection(IEnumerable all) { items = all.Cast<object>().ToList(); }
        public int Count { get { return items.Count; } }
        public object ElementAt(int index) { if (Quirks.OnlyItem) throw new MissingMethodException("ElementAt"); return items[index]; }
        public object Item(int index) { return items[index]; }
        public IEnumerator GetEnumerator() { return items.GetEnumerator(); }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class Node
    {
        internal GuiSession S; internal string Path; internal int Born; internal List<Node> Inside = new List<Node>();
        internal string text = "", tip = ""; internal bool input = false, container = false;
        internal void Alive()
        {
            // SAP GUI throws away the objects of a screen after every round trip.
            if (Path.Contains("/usr") && Born != S.Trips) throw new InvalidOperationException("The object has disconnected from its clients: " + Path);
        }
        public string Id { get { Alive(); return S.Id + "/" + Path; } }
        public string Name { get { return Regex.Replace(Regex.Replace(Path.Substring(Path.LastIndexOf('/') + 1), @"\[[\d,]+\]$", ""), "^(ctxt|txt|chk|rad|cmb|pwd|lbl|btn|tabp|tabs|tbl|cntl|ssub|sub)", ""); } }
        public virtual string Text { get { Alive(); return text; } set { Alive(); if (!input) throw new InvalidOperationException("The property Text is write-protected."); text = value; } }
        public string Tooltip { get { return tip; } }
        public bool Changeable { get { Alive(); return input; } }
        public Collection Children { get { Alive(); if (!container) throw new MissingMemberException("Children"); return new Collection(Inside); } }
        public void SetFocus() { Alive(); S.Focus = Path; }
        public GuiScrollbar VerticalScrollbar { get { return MakeScrollbar(); } }
        internal virtual GuiScrollbar MakeScrollbar() { throw new MissingMemberException("VerticalScrollbar"); }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiField : Node
    {
        internal string label = ""; internal bool need = false;
        public bool Required { get { return need; } }
        public Node LeftLabel { get { return label == "" ? null : new Node { S = S, Path = "label", text = label }; } }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiTick : GuiField
    {
        internal bool on = false;
        public bool Selected { get { Alive(); return on; } set { Alive(); on = value; } }
        public void Select() { Alive(); S.Go("pick " + Path); }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiEntry { public string Key { get; set; } public string Value { get; set; } }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiChoice : GuiField
    {
        internal string key = ""; internal List<GuiEntry> all = new List<GuiEntry>();
        public string Key { get { Known(); return key; } set { Known(); Choose(all.FirstOrDefault(e => e.Key == value)); } }
        public string Value { get { return text; } set { Choose(all.FirstOrDefault(e => e.Value == value)); } }
        private static void Known() { if (Quirks.TextOnlyChoices) throw new NotImplementedException(); }
        internal void Choose(GuiEntry e) { if (e == null) throw new ArgumentException("no such entry"); key = e.Key; text = e.Value; }
        public Collection Entries { get { return new Collection(all); } }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiButton : Node { public void Press() { Alive(); S.Go("press " + Path); } }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiTab : Node { public void Select() { Alive(); S.Go("pick " + Path); } }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiMenu : Node { public void Select() { S.Go("pick " + Path); } }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiTabStrip : Node { internal Node open; public Node SelectedTab { get { return open; } } }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiScrollbar
    {
        internal int at, most; internal Action<int> move;
        public int Position { get { return at; } set { if (value < 0 || value > most) throw new ArgumentOutOfRangeException("Position"); at = value; move(value); } }
        public int Maximum { get { return most; } }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiColumn { public string Title { get; set; } }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiRow { internal IList chosen; internal int at; public bool Selected { get { return chosen.Contains(at); } set { chosen.Remove(at); if (value) chosen.Add(at); } } }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiTable : Node
    {
        internal int rows, seen, top; internal List<GuiColumn> columns = new List<GuiColumn>(); internal Action<int> move;
        public int RowCount { get { return rows; } }
        public int VisibleRowCount { get { return seen; } }
        public Collection Columns { get { return new Collection(columns); } }
        public Node GetCell(int row, int column)
        {
            Alive();
            string end = "[" + column + "," + row + "]";
            Node cell = Inside.FirstOrDefault(n => n.Path.EndsWith(end));
            if (cell == null) throw new ArgumentException("The method got an invalid argument.");
            return cell;
        }
        internal override GuiScrollbar MakeScrollbar() { return new GuiScrollbar { at = top, most = Math.Max(0, rows - seen), move = move }; }
        public GuiRow GetAbsoluteRow(int row) { return new GuiRow { chosen = S.ChosenRows, at = row }; }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiArea : Node
    {
        internal int at = 0, most = 0;
        internal override GuiScrollbar MakeScrollbar() { return new GuiScrollbar { at = at, most = most, move = n => S.Go("scroll " + n) }; }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiShell : Node { internal string sub = ""; public string SubType { get { return sub; } } }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiHtml : GuiShell { public GuiBrowser BrowserHandle { get { return text == "" ? null : new GuiBrowser { words = text }; } } }
    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiBrowser { internal string words; public GuiBrowser Document { get { return this; } } public GuiBrowser body { get { return this; } } public string innerText { get { return words; } } }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiTools : GuiShell
    {
        internal IList tools = new object[0];
        internal IDictionary One(int i) { return (IDictionary)tools[i]; }
        public int ButtonCount { get { return tools.Count; } }
        public string GetButtonId(int i) { return D.Str(One(i), "tool"); }
        public string GetButtonText(int i) { return D.Str(One(i), "text"); }
        public string GetButtonTooltip(int i) { return D.Str(One(i), "tip"); }
        public bool GetButtonEnabled(int i) { return true; }
        public void PressButton(string id) { S.Go("tool " + Path + " " + id); }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiGrid : GuiShell
    {
        internal List<string> names = new List<string>(), titles = new List<string>(); internal List<List<string>> data = new List<List<string>>();
        internal IList tools = new object[0]; internal List<string> inputs = new List<string>(); internal int first = 0, seen = 10, row = -1; internal string column = "";
        public int RowCount { get { Alive(); return data.Count; } }
        public int VisibleRowCount { get { return seen; } }
        public int FirstVisibleRow { get { return first; } set { first = value; } }
        public Collection ColumnOrder { get { return new Collection(names); } }
        public string GetDisplayedColumnTitle(string name) { return titles[names.IndexOf(name)]; }
        public string GetCellValue(int r, string name)
        {
            Alive();
            if (names.IndexOf(name) < 0) throw new ArgumentException("no column " + name);
            return r >= first && r < first + seen ? data[r][names.IndexOf(name)] : "";      // other rows are not loaded yet
        }
        public bool GetCellChangeable(int r, string name) { return inputs.Contains(name); }
        public void ModifyCell(int r, string name, string value) { data[r][names.IndexOf(name)] = value; S.Typed[Path + " " + r + " " + name] = value; }
        public void SetCurrentCell(int r, string name) { row = r; column = name; if (names.IndexOf(name) < 0 || r >= data.Count) throw new ArgumentException("no cell"); }
        public void DoubleClickCurrentCell() { S.Go("open " + Path + " " + row); }
        public void ClickCurrentCell() { S.Go("click " + Path + " " + row); }
        public string SelectedRows { get { return string.Join(",", S.ChosenRows.Cast<object>()); } set { S.ChosenRows.Clear(); S.ChosenRows.Add(int.Parse(value)); } }
        public void PressEnter() { S.Go("enter " + Path); }
        internal IDictionary One(int i) { return (IDictionary)tools[i]; }
        public int ToolbarButtonCount { get { return tools.Count; } }
        public string GetToolbarButtonId(int i) { return D.Str(One(i), "tool"); }
        public string GetToolbarButtonText(int i) { return D.Str(One(i), "text"); }
        public string GetToolbarButtonTooltip(int i) { return D.Str(One(i), "tip"); }
        public bool GetToolbarButtonEnabled(int i) { return true; }
        public void PressToolbarButton(string id) { S.Go("tool " + Path + " " + id); }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiTree : GuiShell
    {
        internal IList nodes = new object[0]; internal string chosen = ""; internal List<string> columns = new List<string>();
        internal IDictionary One(string key) { return nodes.Cast<IDictionary>().First(n => D.Str(n, "key") == key); }
        public Collection GetAllNodeKeys() { return new Collection(nodes.Cast<IDictionary>().Select(n => D.Str(n, "key"))); }
        public string GetNodeTextByKey(string key) { return D.Str(One(key), "text"); }
        public int GetTreeType() { return columns.Count == 0 ? 0 : 2; }
        public Collection GetColumnNames() { if (columns.Count == 0) throw new InvalidOperationException("only for column trees"); return new Collection(columns); }
        public string GetItemText(string key, string item) { return Has(item) == 0 ? D.Str(One(key), "text") : ""; }
        private int Has(string item) { int at = columns.IndexOf(item); if (at < 0) throw new ArgumentException("no item " + item); return at; }
        public void SelectItem(string key, string item) { Has(item); chosen = key; }
        public void DoubleClickItem(string key, string item) { Has(item); if (chosen == key) S.Go("open " + Path + " " + key); }
        public bool IsFolder(string key) { return D.Bool(One(key), "folder", false); }
        public bool IsFolderExpanded(string key) { return D.Bool(One(key), "open", false); }
        public int GetHierarchyLevel(string key) { return D.Int(One(key), "level", 0); }
        public void ExpandNode(string key) { S.Go("expand " + Path + " " + key); }
        public void SelectNode(string key) { One(key); chosen = key; }
        public void DoubleClickNode(string key) { if (columns.Count == 0) S.Go("open " + Path + " " + key); }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiBar : Node
    {
        internal IDictionary bar;
        public string MessageType { get { return D.Str(bar, "type"); } }
        public string MessageId { get { return D.Str(bar, "class"); } }
        public string MessageNumber { get { return D.Str(bar, "number"); } }
        public string MessageParameter(int i) { IList v = D.List(bar, "values"); return i < v.Count ? Convert.ToString(v[i]) : ""; }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiWindow : Node
    {
        internal string dialog = ""; internal int handle;
        public int Handle { get { return handle; } }
        public void SendVKey(int key)
        {
            if (S.Windows.Last() != this) throw new InvalidOperationException("The window is not active.");
            S.Go(key == 2 ? "choose " + S.Focus : "key " + key);
        }
        public bool IsPopupDialog() { return dialog != ""; }
        public string PopupDialogText() { return dialog; }
        public string HardCopy(string file, int type) { File.WriteAllBytes(file, new byte[] { 0x89, 0x50, 0x4e, 0x47, 1, 2, 3 }); return file; }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiInfo
    {
        internal GuiSession S;
        public string SystemName { get { return D.Str(S.C.App.World, "system"); } }
        public string Client { get { return D.Str(S.C.App.World, "client"); } }
        public string User { get { return D.Str(S.C.App.World, "user"); } }
        public string Language { get { return "EN"; } }
        public string Transaction { get { return S.Code; } }
        public string Program { get { return S.Program; } }
        public int ScreenNumber { get { return S.Screen; } }
        public int SessionNumber { get { return S.Number; } }
        public bool ScriptingModeReadOnly { get { return false; } }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiSession
    {
        internal GuiConnection C; internal int Number, Handle, Trips = 0, busy = 0, Screen = 100; internal string Code = "SESSION_MANAGER", Program = "SAPLSMTR_NAVIGATION", Focus = "";
        internal List<GuiWindow> Windows = new List<GuiWindow>(); internal IDictionary Page; internal string PageName = ""; internal Se16n Table;
        internal Dictionary<string, string> Typed = new Dictionary<string, string>(); internal Dictionary<string, int> Tops = new Dictionary<string, int>();
        internal ArrayList ChosenRows = new ArrayList();

        public string Id { get { return C.Id + "/ses[" + C.Sessions.IndexOf(this) + "]"; } }
        public bool Busy { get { if (!C.Sessions.Contains(this)) throw new InvalidOperationException("The object has disconnected from its clients."); if (busy > 0) { busy--; return true; } return false; } }
        public GuiInfo Info { get { if (busy > 0) throw new InvalidOperationException("asked while SAP is busy"); return new GuiInfo { S = this }; } }
        public Collection Children { get { return new Collection(Windows); } }
        public void CreateSession() { if (Quirks.PopupBlocks && Windows.Count > 1) throw new InvalidOperationException("a popup is open"); C.Add("SESSION_MANAGER", ""); }
        public void EndTransaction() { Show("SESSION_MANAGER", ""); }
        public void StartTransaction(string code)
        {
            if (Windows.Count > 1) throw new InvalidOperationException("a popup is open");
            Show(code, "start");
        }
        public Node FindById(string id, bool raise)
        {
            Node hit = null;
            foreach (GuiWindow w in Windows) hit = hit ?? Search(w, id);
            if (hit == null && raise) throw new ArgumentException("The control could not be found by id.");
            return hit;
        }
        private static Node Search(Node from, string id)
        {
            if (from.Path == id) return from;
            foreach (Node n in from.Inside) { Node hit = Search(n, id); if (hit != null) return hit; }
            return null;
        }

        internal void Show(string code, string page)
        {
            Code = code; Typed.Clear(); Tops.Clear(); ChosenRows.Clear(); Table = null; Page = null; PageName = page;
            if (code == "SE16N") Table = new Se16n(this);
            else if (C.App.Pages.Contains(code)) Page = D.Dict(D.Dict(C.App.Pages, code), page);
            else if (code != "SESSION_MANAGER") { Code = "SESSION_MANAGER"; Page = new Hashtable { { "title", "SAP Easy Access" }, { "bar", new Hashtable { { "type", "E" }, { "class", "S#" }, { "number", "343" }, { "text", "Transaction " + code + " does not exist" } } } }; }
            Render();
        }

        internal void Render()
        {
            Trips++; busy = 2; Windows.Clear();
            if (Table != null) { Table.Render(); return; }
            Program = D.Str(Page, "program"); Screen = Math.Max(D.Int(Page, "screen", 100), 0);
            Windows.Add(new Builder(this, 0).Build(Page, Page == null ? "SAP Easy Access" : D.Str(Page, "title")));
            Node main = Windows[0];
            main.Inside.Add(new GuiBar { S = this, Path = "wnd[0]/sbar", Born = Trips, bar = D.Dict(Page, "bar"), text = D.Str(D.Dict(Page, "bar"), "text") });
            int n = 1;
            foreach (IDictionary popup in D.List(Page, "popups")) Windows.Add(new Builder(this, n++).Build(popup, D.Str(popup, "title")));
        }

        internal void Go(string what)
        {
            if (Table != null) { Table.Go(what); return; }
            if (what.StartsWith("table ")) { Remember(); Render(); return; }                                 // a scrolled table
            IDictionary go = D.Dict(Page, "go");
            if (!go.Contains(what)) throw new InvalidOperationException(Code + " " + PageName + ": '" + what + "' leads nowhere");
            Remember();
            IDictionary next = go[what] as IDictionary;
            string to = next == null ? Convert.ToString(go[what]) : D.Str(next, "to");
            if (next != null) foreach (IDictionary effect in D.List(next, "do")) Effect(effect);
            if (D.Bool(next, "ends", false)) { C.Sessions.Remove(this); return; }                                // SAP closes the window
            string code = next != null && D.Str(next, "code") != "" ? D.Str(next, "code") : Code;
            if (to == "") to = PageName;
            Dictionary<string, string> kept = Under(code, to) == Under(Code, PageName) ? new Dictionary<string, string>(Typed) : null;
            Show(code, to);
            if (kept != null) { foreach (KeyValuePair<string, string> k in kept) Typed[k.Key] = k.Value; }
            if (next != null && next.Contains("bar")) { Hashtable copy = Page == null ? new Hashtable { { "title", "SAP Easy Access" } } : new Hashtable(Page); copy["bar"] = next["bar"]; Page = copy; }
            Render();
        }

        // A popup page lies "over" the page it belongs to. What was typed there is still there when the popup is gone.
        private string Under(string code, string page) { string over = D.Str(D.Dict(D.Dict(C.App.Pages, code), page), "over"); return code + " " + (over == "" ? page : over); }

        private void Remember() { foreach (GuiWindow w in Windows) Keep(w); }
        private void Keep(Node n)
        {
            GuiTick t = n as GuiTick; GuiChoice c = n as GuiChoice;
            if (n.input && t != null) Typed[Place(n)] = t.on ? "X" : "";
            else if (n.input && c != null) Typed[Place(n)] = c.key;
            else if (n.input && !(n is GuiButton)) Typed[Place(n)] = n.text;
            foreach (Node i in n.Inside) Keep(i);
        }
        internal string Place(Node n)
        {
            // A cell of a table keeps its value when the table is scrolled, so its real row counts.
            Match m = Regex.Match(n.Path, @"^(.*/tbl[^/]*)/(.*)\[(\d+),(\d+)\]$");
            return m.Success ? m.Groups[1].Value + "/" + m.Groups[2].Value + "[" + m.Groups[3].Value + "," + (int.Parse(m.Groups[4].Value) + (Tops.ContainsKey(m.Groups[1].Value) ? Tops[m.Groups[1].Value] : 0)) + "]" : n.Path;
        }

        private string Value(object given)
        {
            string v = Convert.ToString(given);                                  // "=<id>" is what was typed there
            return v.StartsWith("=") ? (Typed.ContainsKey(v.Substring(1)) ? Typed[v.Substring(1)] : "") : v;
        }
        private void Effect(IDictionary effect)
        {
            IDictionary table = D.Dict(D.Dict(C.App.World, "tables"), D.Str(effect, "table"));
            List<string> fields = D.Names(table, "fields");
            IList rows = (IList)table["rows"];
            IDictionary where = D.Dict(effect, "where"), values = D.Dict(effect, "values");
            if (D.Str(effect, "change") == "add")
            {
                object[] row = fields.Select(f => (object)Value(where.Contains(f) ? where[f] : values.Contains(f) ? values[f] : "")).ToArray();
                ArrayList more = new ArrayList(rows); more.Add(row); table["rows"] = more;
                return;
            }
            ArrayList left = new ArrayList();
            foreach (IList row in rows)
            {
                bool hit = where.Keys.Cast<string>().All(f => Convert.ToString(row[fields.IndexOf(f)]) == Value(where[f]));
                if (hit && D.Str(effect, "change") == "delete") continue;
                if (hit) foreach (string f in values.Keys) row[fields.IndexOf(f)] = Se16n.Stored(Value(values[f]));
                left.Add(row);
            }
            table["rows"] = left;
        }
    }

    // Turns the description of a page into controls.
    class Builder
    {
        private readonly GuiSession S; private readonly string root; private readonly Dictionary<string, Node> known = new Dictionary<string, Node>(); private GuiWindow window;
        internal Builder(GuiSession session, int number) { S = session; root = "wnd[" + number + "]"; }

        internal T Put<T>(T node, string path) where T : Node
        {
            node.S = S; node.Path = path; node.Born = S.Trips; known[path] = node;
            int cut = path.LastIndexOf('/');
            string above = path.Substring(0, cut);
            // An id can contain a slash of its own: tbl/1SDCM/SAPLGEN_C005TCTRL_C005
            Match odd = Regex.Match(path, @"^(.*)/((?:tbl|ssub|sub)[^/]*(?:/[A-Z0-9_]+)+)$");
            if (odd.Success && !known.ContainsKey(above)) above = odd.Groups[1].Value;
            Node parent;
            if (!known.TryGetValue(above, out parent)) parent = Put<Node>(above.EndsWith("/usr") ? new GuiArea { container = true } : (above.EndsWith("/shell") ? new GuiShell { container = true, sub = "Splitter" } : new Node { container = true }), above);
            parent.Inside.Add(node);
            return node;
        }

        internal GuiWindow Build(IDictionary page, string title)
        {
            window = new GuiWindow { S = S, Path = root, text = title, container = true, handle = S.Handle, dialog = D.Str(page, "dialog"), Born = S.Trips };
            known[root] = window;
            if (root == "wnd[0]")
            {
                Put(new Node { container = true }, "wnd[0]/mbar"); Put(new Node { container = true }, "wnd[0]/tbar[0]"); Put(new Node { text = "" }, "wnd[0]/tbar[0]/okcd");
                foreach (IDictionary m in D.List(page, "menus")) Menu(D.Str(m, "id"), D.Str(m, "text").Split(new[] { " > " }, StringSplitOptions.None));
            }
            GuiArea area = Put(new GuiArea { container = true }, root + "/usr");
            IDictionary scroll = D.Dict(page, "scroll");
            area.at = D.Int(scroll, "at", 0); area.most = D.Int(scroll, "most", 0);
            foreach (IDictionary t in D.List(page, "tabs")) Tab(t);
            foreach (IDictionary c in D.List(page, "controls")) Control(c);
            foreach (IDictionary b in D.List(page, "buttons")) if (D.Str(b, "tool") == "") Put(new GuiButton { text = D.Str(b, "text"), tip = D.Str(b, "tip"), input = true }, D.Str(b, "id"));
            foreach (IDictionary t in D.List(page, "tables")) Table(t);
            foreach (IDictionary l in D.List(page, "lists")) List(l, D.List(page, "buttons"));
            foreach (IDictionary t in D.List(page, "trees")) Put(new GuiTree { sub = "Tree", nodes = D.List(t, "nodes"), columns = D.Names(t, "columns") }, D.Str(t, "id"));
            foreach (IDictionary t in D.List(page, "texts")) Text(t);
            foreach (IGrouping<string, IDictionary> bar in D.List(page, "buttons").Cast<IDictionary>().Where(b => D.Str(b, "tool") != "" && !known.ContainsKey(D.Str(b, "id"))).ToList().GroupBy(b => D.Str(b, "id")))
                Put(new GuiTools { sub = "Toolbar", tools = bar.ToList() }, bar.Key);
            int n = 0;
            foreach (object kind in D.List(page, "unread")) Put(new GuiHtml { sub = "HTMLViewer" }, root + "/usr/cntlWEB" + n++ + "/shellcont/shell");
            return window;
        }

        private void Menu(string path, string[] texts)
        {
            string[] parts = path.Split('/');
            for (int i = 0; i < texts.Length; i++)
            {
                string p = string.Join("/", parts.Take(3 + i));
                if (!known.ContainsKey(p)) Put(new GuiMenu { text = texts[i], input = true, container = i < texts.Length - 1 }, p);
            }
        }

        private void Tab(IDictionary t)
        {
            string id = D.Str(t, "id"), strip = id.Substring(0, id.LastIndexOf('/'));
            if (!known.ContainsKey(strip)) Put(new GuiTabStrip { container = true }, strip);
            GuiTab tab = Put(new GuiTab { text = D.Str(t, "text"), container = true, input = true }, id);
            if (D.Bool(t, "on", false)) ((GuiTabStrip)known[strip]).open = tab;
        }

        private string Was(Node n, string otherwise) { string p = S.Place(n); return S.Typed.ContainsKey(p) ? S.Typed[p] : otherwise; }

        private void Control(IDictionary c)
        {
            string id = D.Str(c, "id"), kind = Regex.Match(id.Substring(id.LastIndexOf('/') + 1), "^(ctxt|txt|chk|rad|cmb|lbl|pwd)").Value;
            GuiField f;
            if (kind == "lbl" || kind == "pwd") { Put(new Node { text = D.Str(c, "text"), input = kind == "pwd" }, id); return; }
            if (kind == "chk" || kind == "rad") f = new GuiTick { on = D.Bool(c, "on", false) };
            else if (kind == "cmb") f = new GuiChoice { key = D.Str(c, "key"), all = D.List(c, "choices").Cast<IList>().Select(e => new GuiEntry { Key = Convert.ToString(e[0]), Value = Convert.ToString(e[1]) }).ToList() };
            else f = new GuiField();
            f.text = D.Str(c, "text"); f.tip = D.Str(c, "tip"); f.label = D.Str(c, "label"); f.input = D.Bool(c, "input", false); f.need = D.Bool(c, "need", false);
            Put(f, id);
            if (f is GuiTick) ((GuiTick)f).on = Was(f, ((GuiTick)f).on ? "X" : "") == "X";
            else if (f is GuiChoice) { string key = Was(f, ((GuiChoice)f).key); if (key != ((GuiChoice)f).key) ((GuiChoice)f).Choose(((GuiChoice)f).all.First(e => e.Key == key)); }
            else f.text = Was(f, f.text);
        }

        private void Table(IDictionary t)
        {
            string id = D.Str(t, "id"); GuiSession s = S;
            IList cells = D.List(t, "cells"), columns = D.List(t, "columns");
            GuiTable table = new GuiTable { container = true, rows = D.Int(t, "rows", cells.Count), seen = D.Int(t, "seen", cells.Count), top = S.Tops.ContainsKey(id) ? S.Tops[id] : 0 };
            table.move = n => { s.Go("table " + id); s.Tops[id] = n; if (s.Table != null) s.Table.Scroll(n); s.Render(); };
            Put(table, id);
            for (int c = 0; c < columns.Count; c++)
            {
                IDictionary column = (IDictionary)columns[c];
                table.columns.Add(new GuiColumn { Title = D.Str(column, "title") });
                for (int r = 0; r < table.seen && table.top + r < cells.Count; r++)
                {
                    object value = ((IList)cells[table.top + r])[c];
                    if (value == null) continue;
                    string kind = D.Str(column, "kind"); IDictionary own = value as IDictionary;
                    string words = own == null ? Convert.ToString(value) : D.Str(own, "text");
                    Node cell = kind == "chk" ? new GuiTick { on = words == "X" } : new GuiField { text = words };
                    cell.input = D.Bool(own ?? column, "input", false);
                    Put(cell, id + "/" + kind + D.Str(column, "name") + "[" + c + "," + r + "]");
                    if (cell is GuiTick) ((GuiTick)cell).on = Was(cell, ((GuiTick)cell).on ? "X" : "") == "X"; else cell.text = Was(cell, cell.text);
                }
            }
        }

        private void List(IDictionary l, IList buttons)
        {
            string id = D.Str(l, "id"); List<string> names = D.Names(l, "columns"), titles = D.Names(l, "titles");
            Put(new GuiGrid
            {
                sub = "GridView", first = D.Int(l, "first", 0), names = names, titles = titles.Count > 0 ? titles : names.Select(n => "").ToList(), inputs = D.Names(l, "inputs"),
                data = D.List(l, "cells").Cast<IList>().Select(r => r.Cast<object>().Select(v => Convert.ToString(v)).ToList()).ToList(),
                tools = buttons.Cast<IDictionary>().Where(b => D.Str(b, "tool") != "" && D.Str(b, "id") == id).ToList()
            }, id);
        }

        private void Text(IDictionary t)
        {
            bool web = D.Bool(t, "web", false);
            GuiShell shell = web ? new GuiHtml { sub = "HTMLViewer" } : new GuiShell { sub = "TextEdit" };
            shell.text = D.Str(t, "text"); shell.input = D.Bool(t, "input", false);
            Put(shell, D.Str(t, "id"));
            if (!web) shell.text = Was(shell, shell.text);
        }
    }

    // SE16N as it behaves on an S/4HANA system: a field list that scrolls, locked inputs, a result list.
    class Se16n
    {
        private readonly GuiSession S; private string table = "", hits = "500"; private int top = 0; private bool locked = false;
        private readonly Dictionary<string, string> low = new Dictionary<string, string>(), high = new Dictionary<string, string>();
        private List<List<string>> found; private IDictionary bar = new Hashtable(); private readonly bool old;
        const string New = "wnd[0]/usr/subTAB_SUB:SAPLSE16N:0121/tblSAPLSE16NSELFIELDS_TC", Old = "wnd[0]/usr/tblSAPLSE16NSELFIELDS_TC";
        internal Se16n(GuiSession session) { S = session; old = D.Bool(S.C.App.World, "old_release", false); table = S.C.App.LastTable; }

        private IDictionary Data { get { return D.Dict(D.Dict(S.C.App.World, "tables"), table); } }
        private List<string> Fields { get { return D.Names(Data, "fields"); } }
        private int Seen { get { return D.Int(S.C.App.World, "visible", 16); } }

        internal static string Shown(string v) { Match m = Regex.Match(v, @"^(\d{4})-(\d\d)-(\d\d)$"); return m.Success ? m.Groups[3].Value + "." + m.Groups[2].Value + "." + m.Groups[1].Value : v; }
        internal static string Stored(string v) { Match m = Regex.Match(v, @"^(\d\d)\.(\d\d)\.(\d{4})$"); return m.Success ? m.Groups[3].Value + "-" + m.Groups[2].Value + "-" + m.Groups[1].Value : v; }

        internal void Render()
        {
            S.Program = "SAPLSE16N"; S.Screen = found == null ? 100 : 200;
            Hashtable page = new Hashtable();
            string list = old ? "wnd[0]/usr/cntlRESULT_LIST/shellcont/shell" : "wnd[0]/shellcont/shell";
            if (found != null)
            {
                page["lists"] = new object[] { new Hashtable { { "id", list }, { "columns", Fields.ToArray() }, { "cells", found.Select(r => (object)r.Select(v => (object)Shown(v)).ToArray()).ToArray() } } };
            }
            else
            {
                page["controls"] = new object[] { Box("wnd[0]/usr/ctxtGD-TAB", table, !locked), Box("wnd[0]/usr/txtGD-MAX_LINES", hits, true) };
                List<string> names = Fields, closed = D.Names(Data, "locked");
                ArrayList cells = new ArrayList();
                for (int i = 0; i < Math.Max(names.Count, Seen); i++)
                {
                    string n = i < names.Count ? names[i] : null;
                    cells.Add(new object[] { n == null ? "" : "Field " + n, "", n == null || closed.Contains(n) ? null : Value(low, n), n == null || closed.Contains(n) ? null : Value(high, n), "", "", n ?? new string('_', 30) });
                }
                object[] columns = new[] { "txt|SCRTEXT_M|0", "btn|OPTION|0", "ctxt|LOW|1", "ctxt|HIGH|1", "btn|PUSH|0", "chk|MARK|1", "txt|FIELDNAME|0" }.Select(c => (object)new Hashtable { { "kind", c.Split('|')[0] }, { "name", "GS_SELFIELDS-" + c.Split('|')[1] }, { "input", c.EndsWith("1") }, { "title", "" } }).ToArray();
                S.Tops[old ? Old : New] = top;
                if (table != "") page["tables"] = new object[] { new Hashtable { { "id", old ? Old : New }, { "rows", Math.Max(names.Count, Seen) }, { "seen", Seen }, { "columns", columns }, { "cells", cells } } };
            }
            S.Typed.Clear();
            S.Windows.Add(new Builder(S, 0).Build(page, found != null ? table + ": Display of Entries Found" : "General Table Display"));
            S.Windows[0].Inside.Add(new GuiBar { S = S, Path = "wnd[0]/sbar", Born = S.Trips, bar = bar, text = D.Str(bar, "text") });
        }

        private static Hashtable Box(string id, string text, bool input) { return new Hashtable { { "id", id }, { "text", text }, { "input", input } }; }
        private static string Value(Dictionary<string, string> of, string name) { return of.ContainsKey(name) ? of[name] : ""; }

        private void Take()
        {
            Node grid = S.FindById(old ? Old : New, false);
            List<string> names = Fields;
            if (grid != null) foreach (Node cell in grid.Inside)
            {
                Match m = Regex.Match(cell.Path, @"GS_SELFIELDS-(LOW|HIGH)\[\d,(\d+)\]$");
                if (m.Success && top + int.Parse(m.Groups[2].Value) < names.Count) (m.Groups[1].Value == "LOW" ? low : high)[names[top + int.Parse(m.Groups[2].Value)]] = cell.text;
            }
            Node most = S.FindById("wnd[0]/usr/txtGD-MAX_LINES", false);
            if (most != null) hits = most.text;
        }

        private void Say(string type, string cls, string number, string text) { bar = new Hashtable { { "type", type }, { "class", cls }, { "number", number }, { "text", text } }; }

        internal void Go(string what)
        {
            bar = new Hashtable();
            if (what.StartsWith("table ")) { Take(); return; }
            if (what == "key 0")
            {
                string wanted = S.FindById("wnd[0]/usr/ctxtGD-TAB", false).text.ToUpperInvariant();
                IDictionary all = D.Dict(S.C.App.World, "tables");
                if (D.Names(S.C.App.World, "closed_tables").Contains(wanted)) Say("E", "MO", "417", "You are not authorized to view table " + wanted);
                else if (!all.Contains(wanted)) Say("E", "MO", "007", "Table " + wanted + " is not active in the Dictionary");
                else if (D.Names(S.C.App.World, "hidden_tables").Contains(wanted)) { bar = new Hashtable(); S.Render(); S.FindById("wnd[0]/usr/ctxtGD-TAB", false).text = wanted; return; }
                else if (wanted != table) { S.C.App.LastTable = table = wanted; top = 0; low.Clear(); high.Clear(); }
            }
            else if (what == "key 8")
            {
                Take();
                List<string> names = Fields;
                List<List<string>> all = D.List(Data, "rows").Cast<IList>().Select(r => r.Cast<object>().Select(v => Convert.ToString(v)).ToList()).ToList();
                found = all.Where(r => names.All(n => Fits(r[names.IndexOf(n)], Value(low, n), Value(high, n)))).Take(int.Parse(hits)).ToList();
                if (found.Count == 0) { found = null; locked = true; Say("E", "WUSL", "002", "No values found"); }
            }
            else throw new InvalidOperationException("SE16N: '" + what + "' leads nowhere");
            S.Render();
        }

        internal void Scroll(int to) { top = to; }

        private static bool Fits(string value, string from, string to)
        {
            if (from == "" && to == "") return true;
            from = Stored(from); to = Stored(to);
            if (from.Contains("*")) return Regex.IsMatch(value, "^" + Regex.Escape(from).Replace("\\*", ".*") + "$");
            long a, b, v;
            if (to != "" && long.TryParse(value, out v) && long.TryParse(from, out a) && long.TryParse(to, out b)) return a <= v && v <= b;
            return to == "" ? value == from : string.CompareOrdinal(from, value) <= 0 && string.CompareOrdinal(value, to) <= 0;
        }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiConnection
    {
        internal GuiApp App; internal int At; internal List<GuiSession> Sessions = new List<GuiSession>(); private static int handles = 4000;
        public string Id { get { return "/app/con[" + At + "]"; } }
        public string Description { get { return D.Str(App.World, "system") + " test system"; } }
        public bool DisabledByServer { get { return D.Bool(App.World, "scripting_off", false); } }
        public Collection Children { get { return new Collection(Sessions); } }
        public void CloseSession(string id)
        {
            GuiSession s = Sessions.FirstOrDefault(x => x.Id == id || x.Id.EndsWith("/" + id));
            if (s == null) throw new ArgumentException("no session " + id);
            Sessions.Remove(s);
        }
        internal GuiSession Add(string code, string page)
        {
            int number = 1; while (Sessions.Any(s => s.Number == number)) number++;
            GuiSession one = new GuiSession { C = this, Number = number, Handle = ++handles };
            Sessions.Add(one);
            one.Show(code, page == "" ? "start" : page);
            return one;
        }
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.AutoDispatch)]
    public class GuiApp
    {
        internal IDictionary World, Pages; internal string LastTable = ""; private readonly List<GuiConnection> connections = new List<GuiConnection>();
        public GuiApp(IDictionary world)
        {
            World = world; Pages = D.Dict(world, "pages");
            Quirks.OnlyItem = D.Bool(world, "only_item", false); Quirks.TextOnlyChoices = D.Bool(world, "text_only_choices", false); Quirks.PopupBlocks = D.Bool(world, "popup_blocks", false);
            GuiConnection one = new GuiConnection { App = this, At = 0 };
            connections.Add(one);
            foreach (IDictionary w in D.List(world, "windows")) one.Add(D.Str(w, "transaction"), D.Str(w, "page"));
        }
        public int MajorVersion { get { return 8000; } }
        public int MinorVersion { get { return 1; } }
        public int Patchlevel { get { return 5; } }
        public Collection Children { get { return new Collection(connections); } }
        public GuiApp GetScriptingEngine { get { return this; } }
    }
}
