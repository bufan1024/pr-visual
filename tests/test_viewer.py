"""Optional offline browser regression for the refund report."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from uuid import uuid4

from test_render import CLI, ROOT


@unittest.skipUnless(os.environ.get("PR_VISUAL_BROWSER") == "1", "requires agent-browser and Chromium")
class ViewerTest(unittest.TestCase):
    def test_reading_settings_and_expanded_case_survive_a_diff_round_trip(self):
        session = "reading-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        def click(selector):
            browser("scrollintoview", selector)
            browser("click", selector)

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            subprocess.check_output(CLI + ["render", "--input", ROOT / "examples/refund.json",
                                           "--inline", "--output", page])
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("set", "viewport", "390", "844")
                browser("open", page.as_uri())
                click(".type")
                click('[aria-label="纸色"] button:last-child')
                click('[aria-label="正文字号"] button:last-child')
                browser("press", "Escape")
                click(".case-row:last-child .fold-case")
                self.assertEqual(browser("get", "count", ".path-preview .delta-step"), "2")
                self.assertIn("没有回收额度", browser("get", "text", ".path-preview tfoot"))
                click(".case-detail .path")
                browser("wait", ".line.highlight")
                self.assertIn("LoadOrStore", browser("get", "text", ".line.highlight"))
                click(".wide .pad button.link")
                self.assertIn("同一事件首次失败", browser("get", "text", ".case-detail"))
                self.assertEqual(browser("get", "attr", "#app", "data-theme"), "dark")
                self.assertEqual(browser("get", "attr", "#app", "data-size"), "larger")
                self.assertEqual(browser("eval", "document.documentElement.scrollWidth <= innerWidth"), "true")
            finally:
                browser("close")

    def test_coverage_denominators_and_module_filter(self):
        from collect_diff import file_record, snapshot
        from review import shell
        from test_validation import fixture
        from validate_review import validate

        data = fixture()
        data["files"].extend([file_record("new.txt", "new.txt", "added", "@@ -0,0 +1 @@\n+x"),
                              file_record("img", "img", "binary", "", reason="binary")])
        data["snapshot_id"] = snapshot(data["revision"], data["files"], data["original_title"])["snapshot_id"]
        data["coverage"]["reviewed"].append("new.txt")
        data["coverage"]["skipped"].append(dict(file="img", reason="binary"))
        data["modules"].append(dict(id="other", title="Other", summary="Other", files=["new.txt", "img"]))
        data["changes"].append({**data["changes"][0], "id": "no-case"})
        data["coverage"]["checks"] = [dict(id="one", revision=data["revision"]["head"],
                                            test="sample", result="synthetic")]
        data["scenarios"][0].update(verification="reproduced", check_id="one")
        session = "coverage-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        def counts():
            return [browser("get", "text", f".measure:nth-child({i}) strong") for i in range(1, 5)]

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            page.write_text(shell(validate(data)), encoding="utf-8")
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri())
                self.assertEqual(counts(), ["2/3", "1/2", "1/2", "1/3"])
                browser("select", 'select[aria-label="业务模块"]', "other")
                self.assertEqual(counts(), ["1/2", "0/1", "—", "—"])
                for selector in [".review-coverage summary", ".review-coverage .file:nth-child(3) button"]:
                    browser("scrollintoview", selector)
                    browser("click", selector)
                self.assertIn("img", browser("get", "text", ".wide .pad"))
            finally:
                browser("close")

    def test_follow_up_is_scoped_to_the_active_scenario(self):
        session = "pr-visual-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        def click(selector):
            browser("scrollintoview", selector)
            browser("click", selector)

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            subprocess.check_output(CLI + ["render", "--input", ROOT / "examples/refund.json", "--output", page])
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri())
                click(".cases tbody tr:first-child .link")
                click(".panel.prose .btn")
                self.assertEqual(browser("get", "count", "dialog"), "0")
                self.assertEqual(browser("get", "count", ".follow-up details[open]"), "0")
                self.assertIn("复制问题", browser("get", "text", ".follow-up"))
                self.assertNotIn("发送到当前聊天", browser("get", "text", ".follow-up"))
                click(".follow-up .suggestions button:first-child")
                request = browser("get", "value", ".follow-up .request")
                self.assertIn("场景「首次退款」(first)", request)
                self.assertIn("新事件，服务正常", request)
                self.assertIn("接收退款通知 → 检查去重标记", request)
                for side in ["改前", "改后"]:
                    self.assertIn(side + " billing/refund.go:", request)
                self.assertNotIn('{"', request)
                snapshot = json.loads((ROOT / "examples/refund.json").read_text())["snapshot_id"]
                self.assertIn(snapshot, request)
                browser("press", "Escape")
                self.assertEqual(browser("get", "count", ".follow-up"), "0")
                for case, expected in [("first", []), ("repeat", []), ("retry", ["early-claim"])]:
                    browser("select", 'select[aria-label="切换场景"]', case)
                    self.assertEqual(int(browser("get", "count", ".risk-node")), len(expected))
                    self.assertEqual(int(browser("get", "count", ".data-flow")), int(case == "repeat"))
                    if case == "repeat":
                        self.assertIn("事件 → 去重 → 进程内状态", browser("get", "text", ".data-flow"))
                        click(".data-path:last-child button")
                        self.assertIn("LoadOrStore", browser("get", "text", ".line.add.highlight"))
                        click(".wide .pad button.link")
                    self.assertNotIn("false", browser("get", "text", ".node-detail"))
                    click(".node-detail .primary")
                    browser("fill", ".follow-up .question", "正常流程会受影响吗？")
                    preview = browser("get", "value", ".follow-up .request")
                    self.assertTrue(preview.startswith("正常流程会受影响吗？"))
                    self.assertIn(snapshot, preview)
                    title = {"first": "首次退款", "repeat": "重复投递", "retry": "失败后重试"}[case]
                    self.assertIn(f"场景「{title}」({case})", preview)
                    self.assertEqual("early-claim" in preview, bool(expected))
                    click(".node-detail button.primary[aria-expanded=true]")
                self.assertEqual(int(browser("get", "count", ".timeline li")), 7)
                self.assertIn("静态推断", browser("get", "text", ".timeline"))
                click(".timeline section:first-child li:first-child button")
                self.assertIn("Revoke", browser("get", "text", ".line.del.highlight"))
                click(".wide .pad button.link")
                click(".node-detail [data-view=patch]")
                self.assertIn("LoadOrStore", browser("get", "text", ".inline-patch"))
                browser("select", 'select[aria-label="选择代码位置"]', "1")
                self.assertIn("return s.credits.Revoke", browser("get", "text", ".inline-patch .highlight"))
                self.assertEqual(browser("get", "value", 'select[aria-label="切换场景"]'), "retry")
                click(".risk-node")
                click("article .link.path")
                self.assertIn("LoadOrStore", browser("get", "text", ".line.highlight"))
                for view in ["old", "all"]:
                    browser("select", 'select[aria-label="代码视图"]', view)
                    click(".wide .pad .btn:last-child")
                    click(".follow-up .suggestions button:first-child")
                    request = browser("get", "value", ".follow-up .request")
                    if view == "old":
                        self.assertIn("改前 billing/refund.go\n", request)
                        self.assertIn("a" * 40, request)
                        self.assertNotIn("billing/refund.go:", request)
                    else:
                        self.assertIn("改后 billing/refund.go:19", request)
                    browser("press", "Escape")
                self.assertIn("LoadOrStore", browser("get", "text", ".line.highlight"))
                click(".wide .pad button.link")
                self.assertIn("反例检查", browser("get", "text", "article"))
            finally:
                browser("close")

    def test_follow_up_uses_the_available_route_only_after_confirmation(self):
        from review import shell
        from test_validation import fixture

        session = "follow-up-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        def evaluate(script):
            return browser("eval", script)

        # Stub the host and clipboard before mounting. No external chat or system clipboard is used.
        stub = """<script>
        window.sent = [];
        window.reviewHost = {
          canSend: () => window.connected,
          context: async () => window.connected,
          request: async (action, ref, question) => {
            sent.push({action, ref, question});
            return window.receipt;
          }
        };
        Object.defineProperty(navigator, 'clipboard', { value: {
          writeText: async text => {
            if (window.blocked) throw Error('denied');
            window.copied = text;
          }
        }});
        </script>"""
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "host.html"
            page.write_text(shell(fixture(), report_id="refund").replace(
                "<script>window.renderReview(", stub + "<script>window.renderReview("), encoding="utf-8")
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri())
                browser("find", "role", "button", "click", "--name", "行为", "--exact")
                browser("find", "role", "button", "click", "--name", "业务流程", "--exact")
                picker = 'select[aria-label="选择流程节点"]'
                browser("select", picker, "guard")
                trigger = ".node-detail button.primary[aria-expanded]"
                browser("click", trigger)
                browser("fill", ".question", "为什么？")
                browser("press", "Control+Enter")
                copied = evaluate("window.copied")
                self.assertIn("检查去重标记", copied)
                self.assertIn("报告 refund", copied)
                self.assertIn("为什么？", copied)
                self.assertNotIn("LoadOrStore", copied)
                evaluate("window.blocked = true")
                browser("click", ".follow-up .primary")
                self.assertEqual(evaluate("document.activeElement === document.querySelector('.request') && "
                                          "document.activeElement.selectionEnd === copied.length"), "true")
                evaluate("window.connected = true; window.receipt = 'rejected'")
                browser("select", picker, "credits")
                self.assertIn("已关联当前对话", browser("get", "text", ".follow-up .delivery"))
                self.assertEqual(browser("get", "value", ".question"), "")
                self.assertIn("发送到当前聊天", browser("get", "text", ".follow-up"))
                browser("click", ".suggestions button:first-child")
                evaluate("document.querySelector('.question').dispatchEvent(new KeyboardEvent('keydown', "
                         "{key:'Enter', ctrlKey:true, isComposing:true, bubbles:true}))")
                self.assertEqual(evaluate("sent.length"), "0")
                browser("press", "Control+Enter")
                self.assertIn("未接受", browser("get", "text", ".follow-up"))
                self.assertEqual(json.loads(evaluate("sent[0]"))["ref"]["nodeId"], "credits")
                evaluate("window.receipt = 'unknown'")
                browser("click", ".follow-up .primary")
                self.assertIn("避免重复发送", browser("get", "text", ".follow-up"))
                self.assertEqual(evaluate("document.querySelector('.follow-up .primary').disabled"), "true")
                self.assertEqual(evaluate("sent.length"), "2")
                evaluate("window.receipt = 'accepted'")
                browser("select", picker, "guard")
                browser("fill", ".question", "会重复处理吗？")
                evaluate("const send = document.querySelector('.follow-up .primary'); send.click(); send.click()")
                self.assertIn("已发送", browser("get", "text", ".follow-up"))
                self.assertEqual(evaluate("sent.length"), "3")
                self.assertEqual(json.loads(evaluate("sent[2]"))["ref"]["nodeId"], "guard")
            finally:
                browser("close")

    def test_hash_routes_restore_findings_and_code_locations(self):
        session = "routes-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            subprocess.check_output(CLI + ["render", "--input", ROOT / "examples/refund.json",
                                           "--output", page])
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri() + "#/findings?issue=early-claim")
                self.assertEqual(browser("eval", "location.hash").strip('"'), "#/findings?issue=early-claim")
                self.assertIn("首次回收失败后", browser("get", "text", "main .finding-summary"))
                browser("open", page.as_uri() + "#/diff?file=billing%2Frefund.go&line=19&side=new")
                browser("wait", ".line.highlight")
                self.assertIn("LoadOrStore", browser("get", "text", ".line.highlight"))
                browser("eval", 'document.querySelector(\'nav .tab[aria-label="行为"]\').click()')
                self.assertEqual(browser("eval", "location.hash").strip('"'), "#/scenarios")
                browser("eval", "history.back()")
                browser("wait", ".line.highlight")
                self.assertIn("#/diff?file=billing%2Frefund.go&line=19&side=new",
                              browser("eval", "location.hash").strip('"'))
            finally:
                browser("close")

    def test_keyboard_shortcuts_switch_views_and_step_findings(self):
        session = "keys-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        def hash_value():
            return browser("eval", "location.hash").strip('"')

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            subprocess.check_output(CLI + ["render", "--input", ROOT / "examples/refund.json",
                                           "--output", page])
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri())
                browser("press", "3")
                self.assertEqual(hash_value(), "#/findings")
                browser("press", "j")
                self.assertEqual(hash_value(), "#/findings?issue=early-claim")
                browser("press", "2")
                self.assertEqual(hash_value(), "#/scenarios")
                browser("press", "?")
                self.assertEqual(browser("get", "count", "dialog.shortcuts"), "1")
                self.assertIn("键盘快捷键", browser("get", "text", "dialog.shortcuts"))
                self.assertIn("1 – 4", browser("get", "text", "dialog.shortcuts"))
                browser("press", "Escape")
                self.assertEqual(browser("get", "count", "dialog.shortcuts"), "0")
            finally:
                browser("close")

    def test_finding_summary_uses_the_full_width(self):
        session = "layout-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            subprocess.check_output(CLI + ["render", "--input", ROOT / "examples/refund.json",
                                           "--output", page])
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("set", "viewport", "1440", "900")
                browser("open", page.as_uri() + "#/findings?issue=early-claim")
                ratio = float(browser("eval",
                    "(document.querySelector('.finding-summary').getBoundingClientRect().width / "
                    "document.querySelector('.finding-body').getBoundingClientRect().width).toFixed(2)").strip('"'))
                self.assertGreaterEqual(ratio, 0.95)
                self.assertEqual(browser("get", "count", ".finding-body > .code-review"), "1")
            finally:
                browser("close")

    def test_agent_actions_are_secondary_to_the_reading_action(self):
        session = "quiet-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            subprocess.check_output(CLI + ["render", "--input", ROOT / "examples/refund.json",
                                           "--output", page])
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri() + "#/findings?issue=early-claim")
                background = browser("eval",
                    'getComputedStyle(document.querySelector(".agent-controls .btn")).backgroundColor')
                self.assertEqual(background, '"rgba(0, 0, 0, 0)"')
                browser("open", page.as_uri() + "#/overview")
                primary = browser("eval",
                    'getComputedStyle(document.querySelector(".decision-action .btn.primary")).backgroundColor')
                self.assertNotEqual(primary, '"rgba(0, 0, 0, 0)"')
            finally:
                browser("close")

    def test_hash_routes_restore_diff_and_scenario_modes(self):
        session = "modes-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            subprocess.check_output(CLI + ["render", "--input", ROOT / "examples/refund.json",
                                           "--output", page])
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri() + "#/diff?file=billing%2Frefund.go&mode=new")
                self.assertEqual(browser("get", "value", 'select[aria-label="代码视图"]'), "new")
                browser("open", page.as_uri() + "#/scenarios?case=retry&mode=parallel")
                pressed = browser("eval",
                    'document.querySelector(".modes:not(.view-switch) .mode[aria-pressed=true]")?.textContent.trim()')
                self.assertIn("并排对比", pressed)
            finally:
                browser("close")

    def test_evidence_blocks_link_to_their_code_locations(self):
        session = "evidence-" + uuid4().hex[:10]

        def browser(*args):
            return subprocess.check_output(["agent-browser", "--session", session, *args],
                                           text=True, timeout=30).strip()

        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "report.html"
            subprocess.check_output(CLI + ["render", "--input", ROOT / "examples/refund.json",
                                           "--output", page])
            try:
                browser("--allow-file-access", "open", "about:blank")
                browser("open", page.as_uri() + "#/findings?issue=early-claim")
                self.assertEqual(browser("get", "count", ".finding-notes .evidence-ref"), "2")
                self.assertIn("refund.go:19", browser("get", "text", ".finding-notes .evidence-ref"))
                browser("scrollintoview", ".finding-notes .evidence-ref")
                browser("click", ".finding-notes .evidence-ref")
                self.assertIn("#/diff?file=billing%2Frefund.go&line=19&side=old",
                              browser("eval", "location.hash").strip('"'))
            finally:
                browser("close")
