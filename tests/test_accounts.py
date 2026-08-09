import json
import os
import pathlib
import tempfile
import unittest

from arvan import accounts


class TestParse(unittest.TestCase):
    def test_list_form(self):
        got = accounts.parse_accounts(
            {
                "accounts": [
                    {"alias": "a", "apiKey": "k1", "panelToken": "t1", "label": "حساب الف"},
                    {"alias": "b", "api_key": "k2"},
                ]
            }
        )
        self.assertEqual([x.alias for x in got], ["a", "b"])
        self.assertEqual(got[0].panel_token, "t1")
        self.assertEqual(got[0].title, "حساب الف")
        self.assertEqual(got[1].title, "b")  # falls back to the alias
        self.assertEqual(got[1].api_key, "k2")

    def test_bare_list_without_wrapper(self):
        got = accounts.parse_accounts([{"alias": "a", "apiKey": "k"}])
        self.assertEqual(got[0].alias, "a")

    def test_mapping_form(self):
        got = accounts.parse_accounts({"a": {"apiKey": "k1"}, "b": {"panelToken": "t"}})
        self.assertEqual(sorted(x.alias for x in got), ["a", "b"])

    def test_mapping_shorthand_string(self):
        got = accounts.parse_accounts({"a": "Apikey k"})
        self.assertEqual(got[0].api_key, "Apikey k")

    def test_alias_required_in_list_form(self):
        with self.assertRaises(accounts.AccountsError):
            accounts.parse_accounts([{"apiKey": "k"}])

    def test_duplicate_alias_rejected(self):
        with self.assertRaises(accounts.AccountsError):
            accounts.parse_accounts([{"alias": "a", "apiKey": "1"},
                                     {"alias": "a", "apiKey": "2"}])

    def test_bad_shape_rejected(self):
        with self.assertRaises(accounts.AccountsError):
            accounts.parse_accounts("nope")
        with self.assertRaises(accounts.AccountsError):
            accounts.parse_accounts([["not", "a", "dict"]])

    def test_whitespace_stripped(self):
        got = accounts.parse_accounts([{"alias": "a", "apiKey": "  k  "}])
        self.assertEqual(got[0].api_key, "k")


class TestSelect(unittest.TestCase):
    def setUp(self):
        self.all = accounts.parse_accounts(
            [{"alias": "one", "apiKey": "1"}, {"alias": "two", "panelToken": "2"}]
        )

    def test_no_filter_returns_everything(self):
        self.assertEqual(len(accounts.select(self.all, None)), 2)

    def test_filter_is_case_insensitive_and_ordered(self):
        got = accounts.select(self.all, ["TWO", "one"])
        self.assertEqual([x.alias for x in got], ["two", "one"])

    def test_repeated_alias_appears_once(self):
        got = accounts.select(self.all, ["one", "one"])
        self.assertEqual([x.alias for x in got], ["one"])

    def test_unknown_alias_errors_and_lists_known(self):
        with self.assertRaises(accounts.AccountsError) as ctx:
            accounts.select(self.all, ["ghost"])
        self.assertIn("ghost", str(ctx.exception))
        self.assertIn("one", str(ctx.exception))

    def test_require_filters_by_credential(self):
        self.assertEqual([x.alias for x in accounts.require(self.all, "api")], ["one"])
        self.assertEqual([x.alias for x in accounts.require(self.all, "panel")], ["two"])


class TestLoad(unittest.TestCase):
    """Runs in an empty temp cwd: load_accounts() falls back to ./accounts.json,
    and a real one in the repo would decide these tests instead of the code."""

    def setUp(self):
        self.saved = {k: os.environ.get(k) for k in
                      (accounts.FILE_ENV, accounts.INLINE_ENV, "ARVAN_API_KEY",
                       "ARVAN_PANEL_TOKEN", "ARVAN_ACCOUNT_ALIAS")}
        for k in self.saved:
            os.environ.pop(k, None)
        self.cwd = os.getcwd()
        self.tmp = tempfile.TemporaryDirectory()
        os.chdir(self.tmp.name)

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_explicit_path(self):
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "acc.json"
            path.write_text(json.dumps([{"alias": "x", "apiKey": "k"}]), encoding="utf-8")
            got = accounts.load_accounts(str(path))
            self.assertEqual(got[0].alias, "x")

    def test_empty_accounts_file_errors_cleanly(self):
        path = pathlib.Path("empty.json")
        path.write_text("", encoding="utf-8")
        with self.assertRaises(accounts.AccountsError):
            accounts.load_accounts(str(path))

    def test_invalid_json_file_errors_cleanly(self):
        path = pathlib.Path("bad.json")
        path.write_text("{nope", encoding="utf-8")
        with self.assertRaises(accounts.AccountsError):
            accounts.load_accounts(str(path))

    def test_missing_explicit_path_errors(self):
        with self.assertRaises(accounts.AccountsError):
            accounts.load_accounts("/no/such/accounts.json")

    def test_inline_env(self):
        os.environ[accounts.INLINE_ENV] = json.dumps([{"alias": "inline", "apiKey": "k"}])
        self.assertEqual(accounts.load_accounts()[0].alias, "inline")

    def test_inline_env_invalid_json(self):
        os.environ[accounts.INLINE_ENV] = "{oops"
        with self.assertRaises(accounts.AccountsError):
            accounts.load_accounts()

    def test_single_key_environment_fallback(self):
        os.environ["ARVAN_API_KEY"] = "Apikey k"
        os.environ["ARVAN_ACCOUNT_ALIAS"] = "solo"
        got = accounts.load_accounts()
        self.assertEqual(got[0].alias, "solo")
        self.assertEqual(got[0].api_key, "Apikey k")

    def test_nothing_configured(self):
        self.assertEqual(accounts.load_accounts(), [])

    def test_suffixed_env_vars_build_accounts(self):
        os.environ["ARVAN_ACCOUNT_CLASSEH_PANEL_TOKEN"] = "Bearer aaa"
        os.environ["ARVAN_ACCOUNT_CLASSEH_API_KEY"] = "Apikey k"
        os.environ["ARVAN_ACCOUNT_CLASSEH_LABEL"] = "کلاسه"
        os.environ["ARVAN_ACCOUNT_SECOND_ONE_PANEL_TOKEN"] = "Bearer bbb"
        try:
            got = {a.alias: a for a in accounts.load_accounts()}
            self.assertEqual(sorted(got), ["classeh", "second-one"])
            self.assertEqual(got["classeh"].panel_token, "Bearer aaa")
            self.assertEqual(got["classeh"].api_key, "Apikey k")
            self.assertEqual(got["classeh"].title, "کلاسه")
            self.assertEqual(got["second-one"].panel_token, "Bearer bbb")
            self.assertEqual(got["second-one"].api_key, "")
        finally:
            for k in list(os.environ):
                if k.startswith("ARVAN_ACCOUNT_"):
                    del os.environ[k]

    def test_suffixed_env_ignores_blank_values(self):
        os.environ["ARVAN_ACCOUNT_EMPTY_PANEL_TOKEN"] = "   "
        try:
            self.assertEqual(accounts.load_accounts(), [])
        finally:
            del os.environ["ARVAN_ACCOUNT_EMPTY_PANEL_TOKEN"]

    def test_accounts_file_beats_suffixed_env(self):
        os.environ["ARVAN_ACCOUNT_FROMENV_API_KEY"] = "k"
        pathlib.Path("accounts.json").write_text(
            json.dumps([{"alias": "fromfile", "apiKey": "k"}]), encoding="utf-8"
        )
        try:
            self.assertEqual([a.alias for a in accounts.load_accounts()], ["fromfile"])
        finally:
            del os.environ["ARVAN_ACCOUNT_FROMENV_API_KEY"]

    def test_accounts_json_in_cwd_is_found(self):
        pathlib.Path("accounts.json").write_text(
            json.dumps([{"alias": "local", "apiKey": "k"}]), encoding="utf-8"
        )
        self.assertEqual(accounts.load_accounts()[0].alias, "local")


if __name__ == "__main__":
    unittest.main()
