import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

import hubspot_check as hc

HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLE = os.path.join(HERE, "example")


def hits(text, path="x.ts", hubspot_file=True):
    return [(f.match, f.deadline, f.replacement) for f in hc.scan_text(text, path, hubspot_file)]


def write(root, rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class PathTests(unittest.TestCase):
    def test_oauth_v1_endpoints(self):
        self.assertEqual(hits('fetch("https://api.hubapi.com/oauth/v1/token")'),
                         [("/oauth/v1/token", "2027-02-16", "POST /oauth/2026-03/token")])
        self.assertEqual(hits("https://api.hubapi.com/oauth/v1/access-tokens/" + "abc")[0][2],
                         "POST /oauth/2026-03/token/introspect")
        found = hits("DELETE https://api.hubapi.com/oauth/v1/refresh-tokens/{token}")
        self.assertEqual(found[0][1], "2027-02-16")
        self.assertIn("/oauth/2026-03/token/revoke", found[0][2])

    def test_oauth_v3_is_september_with_oauth_replacement(self):
        self.assertEqual(hits("request.post('https://api.hubapi.com/oauth/v3/token', {")[0],
                         ("/oauth/v3/", "2027-09", "/oauth/2026-03/token"))
        self.assertEqual(hits('"https://api.hubapi.com/oauth/v3/introspect"')[0][2], "/oauth/2026-03/token/introspect")

    def test_oauth_v1_is_not_also_reported_as_september(self):
        self.assertEqual(len(hits('"https://api.hubapi.com/oauth/v1/token"')), 1)

    def test_date_based_paths_are_fine(self):
        for text in ['"https://api.hubapi.com/oauth/2026-03/token"', '"/crm/objects/2026-09/contacts"',
                     '"https://api.hubapi.com/crm/objects/2026-09/deals"']:
            self.assertEqual(hits(text), [], text)

    def test_v4_date(self):
        self.assertEqual(hits('"https://api.hubapi.com/crm/v4/associations/deals/contacts/batch/read"'),
                         [("/crm/v4/", "2027-03-30", "date-based version 2026-09")])
        self.assertEqual(hits("POST /automation/v4/actions/123")[0][1], "2027-03-30")

    def test_v1_to_v3_are_september(self):
        self.assertEqual(hits("https://api.hubapi.com/contacts/v1/lists")[0][:2], ("/contacts/v1/", "2027-09"))
        self.assertEqual(hits('"/cms/v3/pages/site-pages"')[0][1], "2027-09")
        self.assertEqual(hits('"/email/public/v1/subscriptions"')[0][0], "/email/public/v1/")

    def test_crm_objects_v3_gets_exact_replacement(self):
        self.assertEqual(hits('"/crm/v3/objects/contacts?limit=10"')[0][2], "/crm/objects/2026-09/contacts")

    def test_template_literal_and_concatenation(self):
        self.assertEqual(hits("fetch(`${BASE}/crm/v3/objects/deals`)")[0][0], "/crm/v3/")
        self.assertEqual(hits('BASE + "/crm/v4/associations"')[0][0], "/crm/v4/")

    def test_other_hosts_and_unknown_prefixes_stay_quiet(self):
        for text in ['"https://api.example.com/crm/v3/objects"', '"https://graph.facebook.com/v1/me"',
                     '"/api/v1/users"', '"/v2/payments"', '"https://api.stripe.com/v1/charges"',
                     "https://example.com/oauth/v1/token"]:
            self.assertEqual(hits(text), [], text)

    def test_bare_paths_need_a_hubspot_file(self):
        self.assertEqual(hits('"/crm/v3/objects/contacts"', hubspot_file=False), [])
        self.assertEqual(len(hits('"https://api.hubapi.com/crm/v3/objects/contacts"', hubspot_file=False)), 1)

    def test_eu_host(self):
        self.assertEqual(hits("https://api-eu1.hubapi.com/crm/v3/objects/deals")[0][1], "2027-09")

    def test_hubspot_com_host(self):
        self.assertEqual(hits('requests.get("https://api.hubspot.com/contacts/v1/lists/all")', hubspot_file=False)[0][:2],
                         ("/contacts/v1/", "2027-09"))
        self.assertEqual(hits('"https://api.hubspot.com/oauth/v1/token"', hubspot_file=False)[0][1], "2027-02-16")
        self.assertEqual(hits('"https://app.hubspot.com/oauth/authorize?client_id=1"'), [])

    def test_google_analytics_is_not_hubspot_analytics(self):
        self.assertEqual(hits('GA = "/analytics/v3/data/ga"'), [])
        self.assertEqual(hits('"/analytics/v2/reports/totals/total"')[0][1], "2027-09")

    def test_file_decides_by_itself(self):
        self.assertEqual(list(hc.scan_text('okta = "/oauth/v1/token"', "stripe.js")), [])
        self.assertEqual(len(list(hc.scan_text('// HubSpot\nconst p = "/crm/v3/objects/deals"', "hub.ts"))), 1)

    def test_one_hit_per_line_and_label(self):
        self.assertEqual(len(hits('"https://api.hubapi.com/crm/v3/a" "https://api.hubapi.com/crm/v3/b"')), 1)

    def test_design_manager_endpoint(self):
        self.assertEqual(hits('fetch("/_hcms/api/quote")', "home.html"),
                         [("/_hcms/api/", "2027-02-01", "/hs/serverless/ in a developer project")])


class SdkTests(unittest.TestCase):
    def test_node_oauth_calls(self):
        self.assertEqual(hits("await hubspot.oauth.tokensApi.create('refresh_token')")[0][:2],
                         ("oauth tokens create (SDK)", "2027-02-16"))
        self.assertEqual(hits("client.oauth.refreshTokensApi.archive(t)")[0][2], "POST /oauth/2026-03/token/revoke")

    def test_python_oauth_calls_name_the_python_release(self):
        f = next(hc.scan_text("client.oauth.tokens_api.create(grant_type='refresh_token')", "auth.py", True))
        self.assertEqual(f.deadline, "2027-02-16")
        self.assertIn(hc.SDK_PY_LATEST, f.note)
        f = next(hc.scan_text("client.oauth.tokensApi.create()", "auth.ts", True))
        self.assertIn(hc.SDK_NODE_LATEST, f.note)

    def test_oauth_calls_point_to_the_sdk_v3_client(self):
        f = next(hc.scan_text("client.oauth.accessTokensApi.get(token)", "auth.ts", True))
        self.assertIn("oauth.v3.advancedApi", f.note)
        f = next(hc.scan_text("client.oauth.refresh_tokens_api.archive(token)", "auth.py", True))
        self.assertIn("oauth.v3.advanced_api", f.note)
        f = next(hc.scan_text("client.crm.associations.v4.basicApi.getPage(a, b, c)", "deals.ts", True))
        self.assertNotIn("oauth.v3", f.note)

    def test_v4_sdk_modules(self):
        self.assertEqual(hits("client.crm.associations.v4.basicApi.getPage('deals', id, 'contacts')")[0][1], "2027-03-30")
        self.assertEqual(hits("client.automation.actions.definitionsApi.getPage(appId)")[0][1], "2027-03-30")

    def test_sdk_calls_need_a_hubspot_repo(self):
        self.assertEqual(hits("x.automation.actions.run()", hubspot_file=False), [])

    def test_dependencies(self):
        f = list(hc.scan_dependency_file('{"dependencies": {"@hubspot/api-client": "^13.4.0"}}', "p", "package.json"))
        self.assertEqual([(x.match, x.deadline) for x in f], [("@hubspot/api-client ^13.4.0", "2027-09")])
        f = list(hc.scan_dependency_file("requests==2.32.3\nhubspot-api-client==12.0.0  # crm\n", "r", "requirements.txt"))
        self.assertEqual(f[0].match, "hubspot-api-client==12.0.0")
        f = list(hc.scan_dependency_file('dependencies = ["hubspot-api-client>=11"]\n', "p", "pyproject.toml"))
        self.assertEqual(f[0].match, "hubspot-api-client>=11")
        self.assertEqual(list(hc.scan_dependency_file("hubspot-api-client\n", "n", "notes.txt")), [])


class ProjectTests(unittest.TestCase):
    def project(self, version):
        return list(hc.scan_project_file('{"name": "a", "srcDir": "src", "platformVersion": "%s"}' % version,
                                         "hsproject.json"))

    def test_versions(self):
        self.assertEqual(self.project("2025.2")[0].deadline, "2027-03")
        for v in ["2025.1", "2023.2", "2023.1"]:
            self.assertEqual(self.project(v)[0].deadline, "already", v)
        for v in ["2026.03", "2026.09"]:
            self.assertEqual(self.project(v), [], v)

    def test_design_manager_folder_vs_project_folder(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, "theme/api.functions/serverless.json", '{"endpoints": {}}')
            write(root, "proj/hsproject.json", '{"platformVersion": "2026.09"}')
            write(root, "proj/src/app/app.functions/serverless.json", '{"appFunctions": {}}')
            write(root, "templates/app.functions/serverless.json", '{"appFunctions": {"f": {"file": "f.js"}}}')
            found = [(f.path, f.match) for f in hc.scan_path(root)]
        self.assertEqual(found, [(os.path.join("theme", "api.functions", "serverless.json"),
                                  "design manager function folder")])

    def test_legacy_public_app_reported_once_and_only_outside_projects(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, "a.ts", 'fetch("https://api.hubapi.com/oauth/2026-03/token")')
            write(root, "b.ts", 'fetch("https://api.hubapi.com/oauth/2026-03/token")')
            found = [f for f in hc.scan_path(root) if f.match == "OAuth app without hsproject.json"]
            self.assertEqual(len(found), 1)
            write(root, "hsproject.json", '{"platformVersion": "2026.09"}')
            found = [f for f in hc.scan_path(root) if f.match == "OAuth app without hsproject.json"]
            self.assertEqual(found, [])


class OutputTests(unittest.TestCase):
    def run_main(self, *args):
        buf = StringIO()
        with redirect_stdout(buf):
            code = hc.main(list(args))
        return code, buf.getvalue()

    def test_example_covers_every_deadline(self):
        code, out = self.run_main(EXAMPLE, "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(sorted({f["deadline"] for f in data["findings"]}),
                         ["2027-02-01", "2027-02-16", "2027-03", "2027-03-30", "2027-09"])
        self.assertEqual(len(data["findings"]), 10)
        self.assertIn("2026.03", data["platform_note"])

    def test_text_output(self):
        _, out = self.run_main(EXAMPLE, "--today", "2026-12-30")
        self.assertIn("Deadline 2027-02-01 (33 days left): 2 hit(s)", out)
        self.assertIn("Deadline March 2027 (HubSpot gives no day; counted from 2027-03-01, 61 days left)", out)
        self.assertIn("Deadline September 2027", out)
        self.assertIn("the migrate-an-app guide says 2026.03", out)
        self.assertLess(out.index("2027-02-16"), out.index("March 2027"))
        self.assertLess(out.index("March 2027"), out.index("2027-03-30"))

    def example_text(self, width):
        findings = sorted(hc.scan_path(EXAMPLE), key=lambda f: (hc.deadline_date(f.deadline), f.path, f.line, f.column))
        return hc.render_text(findings, hc.dt.date(2026, 12, 30), width)

    def test_terminal_width_wraps_without_losing_words(self):
        flat = self.example_text(None)
        for width in (60, 88):
            out = self.example_text(width)
            # same words; only a long deadline heading moves its hit count before the bracket
            self.assertEqual(sorted(out.replace(":", " ").split()), sorted(flat.replace(":", " ").split()))
            for line in out.splitlines():
                if len(line) > width:
                    self.assertTrue(line.strip().startswith("https://"), line)

    def test_wrapped_finding_moves_replacement_under_match(self):
        out = self.example_text(88)
        self.assertIn("  crm-sync/src/auth.ts:15:18  oauth access token get (SDK)\n"
                      "    ->  POST /oauth/2026-03/token/introspect\n", out)
        self.assertIn("Deadline March 2027: 1 hit(s)\n"
                      "    (HubSpot gives no day; counted from 2027-03-01, 61 days left)\n", out)
        self.assertIn("  crm-sync/src/auth.ts:6:50  /oauth/v1/token  ->  POST /oauth/2026-03/token\n", out)

    def test_piped_output_keeps_one_finding_per_line(self):
        _, out = self.run_main(EXAMPLE, "--today", "2026-12-30")
        self.assertEqual(out, self.example_text(None))
        self.assertIn("  crm-sync/src/auth.ts:15:18  oauth access token get (SDK)  ->  POST /oauth/2026-03/token/introspect\n", out)

    def test_fail_within(self):
        self.assertEqual(self.run_main(EXAMPLE, "--today", "2026-12-30", "--fail-within", "30")[0], 0)
        self.assertEqual(self.run_main(EXAMPLE, "--today", "2026-12-30", "--fail-within", "33")[0], 1)

    def test_already_sunset_always_fails_ci(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, "hsproject.json", '{"platformVersion": "2025.1"}')
            code, out = self.run_main(root, "--fail-within", "0")
        self.assertEqual(code, 1)
        self.assertIn("Already sunset: 1 hit(s)", out)

    def test_clean_repo(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, "app.ts", 'fetch("https://api.hubapi.com/crm/objects/2026-09/contacts")')
            write(root, "hsproject.json", '{"platformVersion": "2026.09"}')
            code, out = self.run_main(root)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("No HubSpot 2027 deadline hits found"))

    def test_missing_path(self):
        self.assertEqual(hc.main(["/no/such/path/xyz"]), 2)

    def test_mixed_repository(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, "README.md", "# HubSpot and Stripe sync")
            write(root, "src/stripe.js", 'const okta = "/oauth/v1/token";\nconst p = "/v1/charges";\nconst c = "/crm/v3/objects";')
            write(root, "src/hub.py", 'from hubspot import HubSpot\nPATH = "/crm/v3/objects/contacts"')
            found = [(f.path, f.match) for f in hc.scan_path(root)]
        self.assertEqual(found, [(os.path.join("src", "hub.py"), "/crm/v3/")])

    def test_skips_node_modules(self):
        with tempfile.TemporaryDirectory() as root:
            write(root, "node_modules/@hubspot/api-client/lib/x.js", "'/oauth/v1/token'")
            write(root, "src/a.ts", "// hubspot")
            self.assertEqual(hc.scan_path(root), [])


if __name__ == "__main__":
    unittest.main()
