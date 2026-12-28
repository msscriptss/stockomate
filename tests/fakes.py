"""Stand-ins for the two outside services: the `kite` command and Google Sheets."""
import json
import stat
import sys
from urllib.parse import unquote


class FakeKite:
    """Writes an executable that behaves like `kite --json`, driven by a state file.

    The replies follow docs/guide/scripting.md and troubleshooting.md in
    zerodha/kite-cli: errors go to stdout as JSON with exit code 1.
    """

    SCRIPT = """#!{python} -IS
import json, sys
state = json.load(open({state!r}))
with open({calls!r}, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
command = " ".join(sys.argv[2:4])
reply = state.get(command)
if reply is None:
    sys.stderr.write("error: unrecognized subcommand")
    sys.exit(2)
print(reply["stdout"])
sys.exit(reply["code"])
"""

    def __init__(self, folder):
        self.path = folder / "kite"
        self._state = folder / "state.json"
        self._calls = folder / "calls.log"
        self._calls.write_text("")
        self.replies = {}
        self.path.write_text(
            self.SCRIPT.format(python=sys.executable, state=str(self._state), calls=str(self._calls))
        )
        self.path.chmod(self.path.stat().st_mode | stat.S_IXUSR)
        self._save()

    def _save(self):
        self._state.write_text(json.dumps(self.replies))

    def reply(self, command, data, code=0):
        stdout = data if isinstance(data, str) else json.dumps(data)
        self.replies[command] = {"stdout": stdout, "code": code}
        self._save()

    def fail(self, command, message, kind="Error"):
        self.reply(command, {"ok": False, "error": {"message": message, "type": kind}}, code=1)

    @property
    def calls(self):
        return [json.loads(line) for line in self._calls.read_text().splitlines()]


def holding(symbol, quantity=10, average=100.0, last=120.0, **extra):
    return {
        "tradingsymbol": symbol,
        "exchange": "NSE",
        "quantity": quantity,
        "average_price": average,
        "last_price": last,
        **extra,
    }


class _Response:
    def __init__(self, body, status=200):
        self._body = body
        self.status_code = status
        self.ok = status < 400
        self.text = json.dumps(body)

    def json(self):
        return self._body


class FakeSheetsSession:
    """Answers the Google Sheets HTTP calls that the real gspread client makes."""

    def __init__(self):
        self.tabs = {}
        self.down = False

    def request(self, method, url, params=None, json=None, **_):
        if self.down:
            return _Response({"error": {"code": 503, "message": "unavailable", "status": "UNAVAILABLE"}}, 503)
        path = unquote(url.split("/spreadsheets/sheet-1", 1)[1])
        if method == "get" and path == "":
            sheets = [
                {"properties": {"sheetId": i, "title": title, "index": i,
                                "gridProperties": {"rowCount": 1000, "columnCount": 26}}}
                for i, title in enumerate(self.tabs)
            ]
            return _Response({"spreadsheetId": "sheet-1", "properties": {"title": "x"}, "sheets": sheets})
        if method == "post" and path == ":batchUpdate":
            properties = json["requests"][0]["addSheet"]["properties"]
            self.tabs[properties["title"]] = []
            return _Response({"replies": [{"addSheet": {"properties": {
                "sheetId": len(self.tabs) - 1, "index": len(self.tabs) - 1, **properties}}}]})
        tab = path.split("/values/", 1)[1].removesuffix(":append").split("!")[0].strip("'")
        if method == "get":
            assert path.endswith("!A1:A"), path
            return _Response({"majorDimension": "COLUMNS", "values": [[row[0] for row in self.tabs[tab]]]})
        if method == "post" and path.endswith(":append"):
            assert params["valueInputOption"] == "RAW"
            self.tabs[tab].extend(json["values"])
            return _Response({"updates": {}})
        raise AssertionError(f"unexpected call {method} {url}")
