"""The web chat in a real browser, against a stand-in model (tests/fakemodel.py) so replies stream,
stop and repeat on cue: streaming and cancel (the model stops too, not only the page), Regenerate,
Edit and resend, what one send may carry (the meter, trimming, the too-long refusal), Export,
Rename, Delete with Undo, and code colour. Runs its own dashboard (tests/webharness.py), offline;
skipped without Playwright and Chromium, or with AGX_SKIP_BROWSER=1."""
import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

import workspace
from fakemodel import FakeModel
from webharness import NO_BROWSER, DashboardCase

CODE = "def greet(name):\n    # say hi <b>\n    return \"hi \" + name + str(3)\n"


def non_system(req):
    """What was typed and answered: no instructions, and not the note (the clock and such) in front of the newest message."""
    return [dict(m, content=m["content"].split("</context>\n\n", 1)[-1]) if isinstance(m.get("content"), str) else m
            for m in req["messages"] if m["role"] != "system"]


@unittest.skipIf(NO_BROWSER, "needs Playwright and Chromium")
class WebChat(DashboardCase):
    @classmethod
    def prepare(cls, state_dir):
        cls.fake = FakeModel()
        cls.fake.register(state_dir)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls.fake.stop()

    def setUp(self):
        self.fake.replies.clear()
        self.fake.delay = 0.01

    # -------------------------------------------------------------- helpers
    def chat_page(self, **context):
        pg = self.page(still=True, permissions=["clipboard-read", "clipboard-write"], accept_downloads=True, **context)
        self.opened(pg)
        pg.wait_for_function("WS.state && WS.state.models.some(m => m.provider === 'fake')", timeout=20000)
        pg.evaluate("WS.model = 'fake|fake-1'")
        return pg

    def ask(self, pg, text, wait=True):
        pg.fill("#wsq", text)
        pg.press("#wsq", "Enter")
        if wait:
            pg.wait_for_function("!WS.busy && WS.log.length && !WS.log[WS.log.length - 1].streaming", timeout=20000)

    def menu(self, pg, item):
        pg.click("#chatmore")
        pg.click(f'#chatmenu [data-do="{item}"]')

    def server_chats(self, pg):
        return pg.evaluate("post({action: 'chat_list'}).then(j => j.chats)")

    # -------------------------------------------------------------- streaming, the meter, what one send carries
    def test_a_reply_streams_in_and_the_meter_counts_it(self):
        pg = self.chat_page()
        n0 = len(self.fake.requests)
        pg.fill("#wsq", "hello there")
        self.assertRegex(pg.inner_text("#tokline"), r"^~\d+ / 15k$")
        pg.press("#wsq", "Enter")
        pg.wait_for_function("!WS.busy")
        self.assertIn("Echo: hello there", pg.inner_text("#wslog .wmsg.ai .body"))
        sent = non_system(self.fake.requests[n0])
        self.assertEqual([m["role"] for m in sent], ["user"])
        self.assertEqual(sent[0]["content"], "hello there")
        self.assertRegex(pg.inner_text("#tokline"), r"^~\d+ / 15k$")        # the next send now carries both turns

    def test_the_page_uses_the_servers_own_limits(self):
        pg = self.chat_page()
        self.assertEqual(pg.evaluate("[LIM.turns, LIM.msg, LIM.total]"),
                         [workspace.TURNS, workspace.MSG_CHARS, workspace.TOTAL_CHARS])

    def test_a_long_chat_is_trimmed_to_what_one_send_may_carry_and_says_so(self):
        """Twenty earlier messages of 9,000 characters are far over the 60,000 one send may hold. The
        page used to send the last 14 regardless, and the server answered 'conversation too long'."""
        pg = self.chat_page()
        pg.evaluate("""WS.log = Array.from({length: 20}, (_, i) => ({role: i % 2 ? 'assistant' : 'user', kind: 'text',
            content: ('m' + i + ' ').repeat(3000).slice(0, 9000)})); renderWsLog();""")
        pg.fill("#wsq", "and now?")
        self.assertIn("trimmed", pg.inner_text("#tokline"))
        self.assertIn("warn", pg.get_attribute("#tokline", "class"))
        self.assertIn("left out", pg.get_attribute("#tokline", "title"))
        n0 = len(self.fake.requests)
        pg.press("#wsq", "Enter")
        pg.wait_for_function("!WS.busy")
        sent = non_system(self.fake.requests[n0])
        self.assertEqual(sent[-1]["content"], "and now?")
        self.assertEqual(sent[0]["role"], "user", "the model starts from a question")
        self.assertLessEqual(len(sent), workspace.TURNS)
        self.assertLessEqual(sum(len(m["content"]) for m in sent), workspace.TOTAL_CHARS)
        self.assertGreater(len(sent), 2, "it keeps what fits, not nothing")
        self.assertNotIn("too long", pg.inner_text("#wslog"))
        self.assertIn("Echo: and now?", pg.inner_text("#wslog .wmsg.ai:last-child .body"))

    def test_a_message_over_the_limit_is_refused_and_kept_not_cut_in_silence(self):
        pg = self.chat_page()
        n0 = len(self.fake.requests)
        pg.fill("#wsq", "x" * 25000)
        self.assertIn("too long", pg.inner_text("#tokline"))
        self.assertIn("bad", pg.get_attribute("#tokline", "class"))
        pg.press("#wsq", "Enter")
        self.assertIn("25,000", pg.inner_text("#toast"))
        pg.wait_for_timeout(400)
        self.assertEqual(len(self.fake.requests), n0, "nothing was sent")
        self.assertEqual(pg.evaluate("document.querySelector('#wsq').value.length"), 25000, "the draft is still there")
        self.assertFalse(pg.evaluate("WS.busy"))

    # -------------------------------------------------------------- cancel, regenerate, edit
    def test_escape_stops_the_reply_and_the_model_stops_too(self):
        self.fake.delay = 0.04
        self.fake.replies.append(" ".join(f"word{i}" for i in range(200)))          # about 8 s
        pg = self.chat_page()
        n0, d0 = len(self.fake.requests), self.fake.dropped
        pg.fill("#wsq", "tell me a long story")
        pg.press("#wsq", "Enter")
        pg.wait_for_function("(document.querySelector('#wslog .wmsg.ai .body:not(.thinking)') || {textContent: ''}).textContent.length > 20")
        pg.keyboard.press("Escape")
        pg.wait_for_function("!WS.busy", timeout=5000)
        self.assertEqual(pg.text_content("#wslog .wmsg.ai .note").strip(), "Stopped.")
        shown = pg.text_content("#wslog .wmsg.ai .body").strip()
        self.assertTrue(shown.startswith("word0"), "what had arrived stays")
        self.assertLess(len(shown.split()), 200)
        self.assertTrue(self.fake.wait_for(lambda f: f.dropped > d0, 5), "the model's connection was closed")
        flat = self.fake.words_sent[n0]
        time.sleep(0.5)
        self.assertEqual(self.fake.words_sent[n0], flat, "the model produced nothing more after the stop")
        self.assertLess(self.fake.words_sent[n0], 200)
        self.assertFalse(pg.evaluate("document.querySelector('#composer .c-send').classList.contains('stop')"))
        cid = pg.evaluate("WS.id")
        pg.reload()                                                          # this browser, after a real reload
        pg.wait_for_selector("#boot", state="detached", timeout=15000)
        pg.wait_for_selector("#wslog .wmsg.ai .note")
        self.assertEqual(pg.text_content("#wslog .wmsg.ai .note").strip(), "Stopped.")
        other = self.chat_page()                                             # and one that only has the server's copy
        other.evaluate("id => { location.hash = '#/c/' + id; }", cid)
        other.wait_for_selector("#wslog .wmsg.ai .note", timeout=10000)
        self.assertEqual(other.text_content("#wslog .wmsg.ai .note").strip(), "Stopped.")
        self.assertTrue(other.text_content("#wslog .wmsg.ai .body").strip().startswith("word0"))

    def test_the_stop_button_stops_too(self):
        self.fake.delay = 0.04
        self.fake.replies.append(" ".join(f"w{i}" for i in range(200)))
        pg = self.chat_page()
        pg.fill("#wsq", "go")
        pg.press("#wsq", "Enter")
        pg.wait_for_selector("#composer .c-send.stop")
        self.assertEqual(pg.get_attribute("#composer .c-send", "aria-label"), "Stop")
        pg.click("#composer .c-send")
        pg.wait_for_function("!WS.busy", timeout=5000)
        self.assertEqual(pg.get_attribute("#composer .c-send", "aria-label"), "Send")

    def test_regenerate_replaces_the_last_answer_and_asks_the_same_question(self):
        self.fake.replies += ["first answer", "second answer"]
        pg = self.chat_page()
        n0 = len(self.fake.requests)
        self.ask(pg, "pick a thing")
        pg.hover("#wslog .wmsg.ai")
        self.assertEqual(pg.inner_text('#wslog [data-do="retryMsg"]').strip(), "Regenerate")
        pg.click('#wslog [data-do="retryMsg"]')
        pg.wait_for_function("!WS.busy && WS.log[1] && !WS.log[1].streaming")
        self.assertEqual(pg.inner_text("#wslog .wmsg.ai .body"), "second answer")
        self.assertEqual(pg.evaluate("WS.log.length"), 2, "replaced, not added")
        again = non_system(self.fake.requests[n0 + 1])
        self.assertEqual([(m["role"], m["content"]) for m in again], [("user", "pick a thing")])

    def test_edit_takes_the_last_question_back_and_resends_it_changed(self):
        self.fake.replies += ["answer one", "answer two", "answer three"]
        pg = self.chat_page()
        n0 = len(self.fake.requests)
        self.ask(pg, "one")
        self.ask(pg, "two")
        pg.hover("#wslog .wmsg.you >> nth=1")
        pg.click('#wslog [data-do="editMsg"]')
        self.assertEqual(pg.input_value("#wsq"), "two")
        self.assertEqual(pg.evaluate("WS.log.length"), 2, "the edited turn is taken back")
        pg.fill("#wsq", "three")
        pg.press("#wsq", "Enter")
        pg.wait_for_function("!WS.busy && WS.log.length === 4 && !WS.log[3].streaming")
        sent = [(m["role"], m["content"]) for m in non_system(self.fake.requests[n0 + 2])]
        self.assertEqual(sent, [("user", "one"), ("assistant", "answer one"), ("user", "three")])

    def test_you_can_copy_your_own_message(self):
        pg = self.chat_page()
        self.ask(pg, "copy this please")
        pg.hover("#wslog .wmsg.you")
        pg.click('#wslog .wmsg.you ~ .you-acts [data-do="copyMsg"], #wslog .youwrap [data-do="copyMsg"]')
        self.assertEqual(pg.evaluate("navigator.clipboard.readText()"), "copy this please")

    # -------------------------------------------------------------- export, rename, delete
    def test_export_gives_markdown_and_json_of_the_chat(self):
        reply = "Here it is:\n\n```python\nprint('hi')\n```\n\nDone."
        self.fake.replies += [reply, reply]
        pg = self.chat_page()
        self.ask(pg, "show code")
        with pg.expect_download() as d:
            self.menu(pg, "chatExportMd")
        name = d.value.suggested_filename
        with open(d.value.path(), encoding="utf-8") as f:
            text = f.read()
        self.assertRegex(name, r"^agx-show-code-\d{4}-\d\d-\d\d\.md$")
        self.assertTrue(text.startswith("# show code\n"), text[:60])
        self.assertIn("## You\n\nshow code", text)
        self.assertIn("## AGX · fake-1 via fake\n\nHere it is:", text)
        self.assertIn("```python\nprint('hi')\n```", text)
        with pg.expect_download() as d:
            self.menu(pg, "chatExportJson")
        with open(d.value.path(), encoding="utf-8") as f:
            data = json.load(f)
        self.assertTrue(d.value.suggested_filename.endswith(".json"))
        self.assertEqual(data["title"], "show code")
        self.assertEqual([(m["role"], m["content"]) for m in data["messages"]],
                         [("user", "show code"), ("assistant", reply)])

    def test_the_chat_menu_is_for_chats_that_have_messages_and_closes_on_escape(self):
        pg = self.chat_page()
        self.assertFalse(pg.is_visible("#chatmore"), "an empty chat has nothing to act on")
        self.ask(pg, "hi")
        self.assertTrue(pg.is_visible("#chatmore"))
        pg.click("#chatmore")
        self.assertTrue(pg.is_visible("#chatmenu"))
        self.assertEqual(pg.get_attribute("#chatmore", "aria-expanded"), "true")
        pg.keyboard.press("Escape")
        self.assertFalse(pg.is_visible("#chatmenu"))
        self.assertEqual(pg.get_attribute("#chatmore", "aria-expanded"), "false")
        self.assertEqual(pg.evaluate("document.activeElement.id"), "chatmore", "focus goes back to the button")

    def test_rename_is_saved_on_the_server_and_escape_cancels(self):
        pg = self.chat_page()
        self.ask(pg, "plan the trip")
        self.menu(pg, "chatRename")
        self.assertEqual(pg.evaluate("document.activeElement.className"), "title-in")
        pg.fill(".title-in", "Throwaway")
        pg.keyboard.press("Escape")
        self.assertEqual(pg.inner_text("#chattitle"), "plan the trip", "Escape cancels")
        self.menu(pg, "chatRename")
        pg.fill(".title-in", "Trip  to the   coast")
        pg.press(".title-in", "Enter")
        self.assertEqual(pg.inner_text("#chattitle"), "Trip to the coast")
        self.assertEqual(pg.inner_text(".srow.on .nm"), "Trip to the coast")
        cid = pg.evaluate("WS.id")
        self.assertIn((cid, "Trip to the coast"), [(c["id"], c["title"]) for c in self.server_chats(pg)])
        other = self.chat_page()                                                 # a browser that never saw it
        other.wait_for_selector(f'.srow[href="#/c/{cid}"] .nm')
        self.assertEqual(other.inner_text(f'.srow[href="#/c/{cid}"] .nm'), "Trip to the coast")

    def test_delete_can_be_undone_and_then_really_deletes(self):
        pg = self.chat_page()
        self.ask(pg, "delete me later")
        cid = pg.evaluate("WS.id")
        row = f'.srow[href="#/c/{cid}"]'
        pg.clock.install()
        self.menu(pg, "chatDelete")
        self.assertEqual(pg.inner_text("#toast .toast-act"), "Undo")
        self.assertIn("Chat deleted", pg.inner_text("#toast"))
        pg.wait_for_selector(row, state="detached", timeout=3000)
        self.assertIn(cid, [c["id"] for c in self.server_chats(pg)], "but still on the server for the undo")
        pg.click("#toast .toast-act")
        pg.wait_for_selector(row)
        pg.wait_for_function("id => WS.id === id", arg=cid, timeout=5000)         # and open again
        # the chat is selected at once and its messages arrive from the server a moment later
        pg.wait_for_function("document.getElementById('wslog').innerText.includes('delete me later')", timeout=10000)
        self.assertIn("delete me later", pg.inner_text("#wslog"))
        self.menu(pg, "chatDelete")
        pg.clock.run_for(8600)
        for _ in range(40):
            if cid not in [c["id"] for c in self.server_chats(pg)]:
                break
            pg.wait_for_timeout(100)
        self.assertNotIn(cid, [c["id"] for c in self.server_chats(pg)], "after the grace, deleted for good")

    def test_ctrl_z_undoes_a_delete_from_the_sidebar(self):
        pg = self.chat_page()
        self.ask(pg, "keep me")
        cid = pg.evaluate("WS.id")
        pg.hover(f'.chatrow:has(.srow[href="#/c/{cid}"])')
        pg.click(f'.chatrow:has(.srow[href="#/c/{cid}"]) [data-do="delChat"]')
        pg.wait_for_selector(f'.srow[href="#/c/{cid}"]', state="detached")
        self.assertEqual(pg.evaluate("document.activeElement.id"), "wsq", "the new chat's empty composer has the focus")
        pg.keyboard.press("Control+z")
        pg.wait_for_selector(f'.srow[href="#/c/{cid}"]')
        self.assertIn(cid, [c["id"] for c in self.server_chats(pg)])

    def test_ctrl_z_in_a_field_with_text_is_left_to_the_field(self):
        pg = self.chat_page()
        self.ask(pg, "stay put")
        cid = pg.evaluate("WS.id")
        self.menu(pg, "chatDelete")
        pg.fill("#wsq", "typing now")
        pg.keyboard.press("Control+z")
        pg.wait_for_timeout(300)
        self.assertEqual(pg.locator(f'.srow[href="#/c/{cid}"]').count(), 0, "typed text keeps the field's own undo")
        pg.click("#toast .toast-act")
        pg.wait_for_selector(f'.srow[href="#/c/{cid}"]')

    def test_a_long_title_shortens_instead_of_running_under_the_header_buttons(self):
        self.fake.replies += ["ok"]
        pg = self.chat_page()
        self.ask(pg, "A very long first question that makes a very long title for the header to hold on a phone")
        for width in (360, 390, 430, 768, 1440):
            pg.set_viewport_size({"width": width, "height": 844})
            pg.wait_for_timeout(100)
            box = pg.evaluate("""() => {
              const t = document.querySelector('#chattitle').getBoundingClientRect();
              const next = [...document.querySelector('#view-chat .vbar').children].filter(e => e.offsetParent && !e.contains(document.querySelector('#chattitle')) && e.getBoundingClientRect().left > t.left);
              return {right: t.right, nextLeft: Math.min(...next.map(e => e.getBoundingClientRect().left)), width: t.width};
            }""")
            self.assertLessEqual(box["right"], box["nextLeft"], f"at {width}px the title runs under a header button: {box}")
            self.assertGreater(box["width"], 60, f"at {width}px the title is squeezed to nothing: {box}")

    def test_the_open_menu_has_no_tooltip_over_it(self):
        pg = self.chat_page()
        self.ask(pg, "hi")
        pg.hover("#chatmore")
        self.assertIn("Chat actions", pg.evaluate("getComputedStyle(document.querySelector('#chatmore'), '::after').content"))
        pg.click("#chatmore")
        self.assertEqual(pg.evaluate("getComputedStyle(document.querySelector('#chatmore'), '::after').display"), "none")

    def test_when_agx_cannot_be_reached_it_says_so_and_recovers_by_itself(self):
        pg = self.chat_page()
        attempts = []
        pg.route("**/stream", lambda r: (attempts.append(1), r.abort())[1])
        pg.route("**/api", lambda r: r.abort())
        pg.wait_for_function("document.querySelector('#live').className === 'live off'", timeout=15000)
        self.assertIn("Lost the connection", pg.inner_text("#toast"))
        pg.fill("#wsq", "anyone there?")
        pg.press("#wsq", "Enter")
        pg.wait_for_function("!WS.busy && WS.log.length === 2", timeout=15000)
        said = pg.evaluate("WS.log[1].content")
        self.assertIn("Can’t reach AGX", said, "the message names the real problem, not the models")
        self.assertNotIn("No model could answer", said)
        self.assertEqual(len(attempts), 1, "no second try on Auto when the server itself is unreachable")
        pg.unroute("**/stream")
        pg.unroute("**/api")
        pg.wait_for_function("document.querySelector('#live').className === 'live on'", timeout=15000)
        self.assertIn("Back online", pg.inner_text("#toast"))

    # -------------------------------------------------------------- while it works
    def test_the_checklist_what_you_add_and_its_changes(self):
        pg = self.chat_page()
        pg.evaluate("""() => {
          WS.model = ''; setPerm('plan'); window.sent = [];
          const real = window.fetch, line = o => new TextEncoder().encode(JSON.stringify(o) + '\\n');
          window.fetch = (u, o) => {
            if (u !== '/stream') return real(u, o);
            window.asked = JSON.parse(o.body);
            return Promise.resolve(new Response(new ReadableStream({start(c) { window.push = x => x ? c.enqueue(line(x)) : c.close(); }})));
          };
          const old = post;
          post = b => ['ws_steer', 'ws_rewind'].includes(b.action) ? (sent.push(b), Promise.resolve({ok: true, msg: '1 file put back'})) : old(b);
        }""")
        self.ask(pg, "fix it", wait=False)
        pg.wait_for_function("window.push && WS.busy")
        pg.evaluate("push({at: 5000}); push({tool: {name: 'todo', args: {}}}); push({tool_done: {name: 'todo', summary: 'checklist', todo: [{text: 'read', status: 'done'}, {text: 'fix', status: 'doing'}]}})")
        pg.wait_for_selector("#wslog .todo li.doing")
        self.assertEqual(pg.locator("#wslog .todo li").all_inner_texts(), ["read", "fix"])
        self.assertEqual(pg.get_attribute("#composer .c-send", "aria-label"), "Stop")
        pg.fill("#wsq", "use tabs")
        self.assertEqual(pg.get_attribute("#composer .c-send", "aria-label"), "Send")
        pg.press("#wsq", "Enter")
        pg.wait_for_function("sent.length === 1 && !document.querySelector('#wsq').value")
        self.assertEqual(pg.evaluate("[sent[0].text, sent[0].run === asked.run, WS.busy]"), ["use tabs", True, True])
        pg.evaluate("push({heard: 'use tabs'}); push({tool: {name: 'edit_file', args: {}}}); push({tool_done: {name: 'edit_file', summary: 'edited a.py', changed: true}}); push({delta: 'Done.'}); push({done: true}); push()")
        pg.wait_for_function("!WS.busy")
        self.assertIn("use tabs", pg.inner_text("#wslog .tools"))
        self.assertEqual(pg.evaluate("chatTurns()[0].content"), "fix it\n\n(added while you worked:) use tabs")
        pg.locator('#wslog [data-do="undoFiles"]').click()
        pg.wait_for_function("sent.length === 2")
        self.assertEqual(pg.evaluate("[sent[1].since, sent[1].chat === WS.id]"), [5000, True])
        pg.locator('#wslog [data-do="planGo"]').click()
        pg.wait_for_function("WS.busy && asked.mode === 'auto'")
        self.assertEqual(pg.evaluate("asked.messages[asked.messages.length - 1].content"), "Carry out the plan.")
        pg.evaluate("push({delta: 'ok'}); push()")

    def test_an_open_page_takes_an_update_by_itself(self):
        pg = self.chat_page()
        asked = []

        def wall(route):
            asked.append(route.request.url)
            if "b=abc123" not in route.request.url:          # a page that knows the new one waits for the next wallpaper
                route.fulfill(json={"ok": True, "has": False, "k": "", "build": "abc123"})
        pg.route("**/api/wall?*", wall)
        pg.evaluate("window.old = true")
        pg.fill("#wsq", "half a message")
        pg.evaluate("newBuild('abc123')")
        pg.wait_for_timeout(4500)
        self.assertTrue(pg.evaluate("window.old"), "not while something is half-typed")
        pg.fill("#wsq", "")
        pg.wait_for_function("!window.old", timeout=15000)
        pg.wait_for_selector("#boot", state="detached", timeout=15000)
        pg.evaluate("window.old = true")
        pg.evaluate("newBuild('abc123')")
        pg.wait_for_timeout(4500)
        self.assertTrue(pg.evaluate("window.old"), "once for each update, never round and round")

    def test_the_server_tells_an_old_page_at_once(self):
        import json
        import time
        import urllib.request
        t = time.time()
        with urllib.request.urlopen(self.url + "api/wall?k=&b=000000", timeout=10) as r:
            build = json.load(r)["build"]
        self.assertLess(time.time() - t, 3)
        with urllib.request.urlopen(self.url, timeout=10) as r:
            self.assertIn(f'name="agx-build" content="{build}"', r.read().decode())

    def test_the_chat_icon_shows_the_chats(self):
        for width in (1440, 820):
            pg = self.chat_page(width=width)
            shown = lambda: pg.wait_for_function("(() => { const r = document.querySelector('#sidechats').getBoundingClientRect(); return sideIsOpen() && r.width > 100 && r.left >= 0; })()", timeout=5000)
            icon = pg.locator('.rail [data-nav="chat"]')
            pg.evaluate("setSide(false); document.body.classList.add('side-closed')")          # folded: the icons stay, also in half a screen
            where = pg.evaluate("location.hash")
            icon.click()
            shown()
            self.assertEqual(pg.evaluate("location.hash"), where, "the chat you are in stays")
            if width == 1440:                                  # in half a window the open bar is a drawer over the page
                icon.click()
                self.assertFalse(pg.evaluate("sideIsOpen()"), "a second click hides them")
                self.assertEqual(pg.evaluate("location.hash"), where)
                pg.keyboard.type("hello")
                self.assertEqual(pg.input_value("#wsq"), "hello")
                pg.fill("#wsq", "")
                pg.keyboard.press("Alt+1")
                self.assertFalse(pg.evaluate("sideIsOpen()"), "the key goes home and leaves the panel alone")
            pg.evaluate("setSide(false); location.hash = '#/images'")
            pg.wait_for_function("VIEW === 'images'")
            pg.evaluate("if (WIDE.matches) DO.fold(document.querySelector('[data-sec=chats] .fold'))")
            icon.click()
            pg.wait_for_function("VIEW === 'chat'")
            shown()
            self.assertFalse(pg.evaluate("document.querySelector('[data-sec=chats]').classList.contains('folded')"))

    def test_the_chat_panel_is_as_wide_as_you_drag_it(self):
        pg = self.chat_page()
        width = lambda: round(pg.evaluate("document.querySelector('#side').getBoundingClientRect().width"))
        own, at = width(), pg.locator("#sidegrip").bounding_box()
        x, y = at["x"] + 6, at["y"] + 300

        def drag(by):
            pg.mouse.move(x, y)
            pg.mouse.down()
            pg.mouse.move(x + by, y, steps=4)
            pg.mouse.up()
        drag(100)
        self.assertEqual(width(), own + 100)
        pg.reload()
        self.opened(pg)
        self.assertEqual(width(), own + 100, "it is kept")
        pg.focus("#sidegrip")
        pg.keyboard.press("ArrowLeft")
        self.assertEqual(width(), own + 84)
        pg.locator("#sidegrip").dblclick(position={"x": 6, "y": 300})
        self.assertEqual(width(), own)
        drag(-600)
        self.assertEqual(width(), own - 48, "never too narrow to read")

    # -------------------------------------------------------------- code colour
    def test_code_is_coloured_without_changing_what_is_copied_or_letting_markup_through(self):
        self.fake.replies.append("Try:\n\n```python\n" + CODE + "```\n\nand this:\n\n```brainfuck\n+++<b>x</b>\n```")
        pg = self.chat_page()
        self.ask(pg, "greet function")
        first, second = pg.locator("#wslog .artifact").nth(0), pg.locator("#wslog .artifact").nth(1)
        for kind in ("k", "c", "s", "n"):
            self.assertGreater(first.locator(f".tok-{kind}").count(), 0, kind)
        self.assertEqual(pg.evaluate("document.querySelectorAll('#wslog .artifact code b').length"), 0, "markup in code stays text")
        self.assertEqual(pg.evaluate("[...document.querySelectorAll('#wslog .artifact code')][0].textContent"), CODE.rstrip("\n"))
        self.assertEqual(second.locator("[class^=tok-]").count(), 0, "a language it does not know is left plain")
        self.assertEqual(second.locator("code").inner_text(), "+++<b>x</b>")
        first.locator('[data-do="artCopy"]').click()
        self.assertEqual(pg.evaluate("navigator.clipboard.readText()"), CODE.rstrip("\n"), "copy gives the code, not the colour")


if __name__ == "__main__":
    unittest.main()
