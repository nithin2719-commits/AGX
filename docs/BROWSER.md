# The browser

AGX's assistant has a real web browser: Chromium, driven through Playwright.
It opens pages that need JavaScript, reads them, clicks, types, picks from
lists, presses keys, scrolls, goes back, works with tabs and takes screenshots.
`read_url` is still there for plain articles (it is faster); the browser is for
everything a person would do in one.

```
› Use the browser: open github.com/trending, switch the Language filter to Rust and list the top 3 repos.
   ⎿  opened Trending repositories on GitHub today · GitHub
 ? Let AGX click the button “Language: Any” on github.com?   y yes  n no  a always
   ⎿  clicked the button “Language: Any” on github.com
   ⎿  typed into the text box “Type or choose a language” on github.com
   ⎿  clicked the option “Rust” on github.com
 ● 1. xerj-org / xerj — …
```

It works in all of AGX: `agx` in the terminal, the web app's chat, Telegram
(the phone assistant drives the browser on your computer) and routines.

## Your own Chrome

With AGX's extension the assistant works in the Chrome you use every day, with the sites you are signed in to:

1. Open `chrome://extensions` and switch on **Developer mode** (top right).
2. Press **Load unpacked** and choose the `extension` folder inside your AGX folder.

That is all: it finds AGX on this computer by itself, and loads itself again when AGX is updated. Its badge says ON.

- **AGX has one tab**, in a blue group called AGX, and stays in it whatever you look at. It opens pages in the background and does not
  take your mouse or your keyboard. *Show me* brings the tab to the front.
- **Your own tabs** are used only when you point at one ("this page", "the YouTube tab"), and AGX never navigates one of them away.
- **To stop it**, press *Cancel* in the bar Chrome shows ("AGX Browser Control started debugging this browser"), send */stop*, or switch
  the extension off in its popup. The bar goes by itself when AGX has been idle for half a minute.
- The rules below hold there as well.

Without the extension AGX uses a hidden browser of its own.

## How the assistant sees a page

After every step it gets the page's text and a numbered list of what can be
clicked or typed into, and it acts on those numbers:

```
[4] link "Pricing" -> /pricing
[7] search "Search Wikipedia" (empty)
[9] button "Sign in"
[12] checkbox "Remember me" (off)
[15] select "Country" = India [India | Nepal | …]
[31] link "Careers" -> /careers ·
(· = not visible right now: scrolled away, covered, or inside a closed menu)
```

In your Chrome an element keeps its number for as long as the page lives. What is on screen comes first, so an open menu's items lead the list. After a
click or typing it waits until the page stops changing (menus that filter as
you type, results that render late) before it looks again.

Actions: `open` (a url, optionally in a new tab), `click`, `type` (optionally
pressing Enter), `select`, `check`, `press` (Enter, Escape, Tab, arrows,
PageDown, Control+F …), `hover`, `scroll` (up, down, top, bottom), `read` (more
of the page text), `find` (text on the page), `back`, `forward`, `reload`,
`tabs`, `tab`, `close_tab`, `screenshot` and `wait`.

## You stay in charge

- **Reading is free; acting is asked.** Opening, reading, scrolling and
  screenshots need no OK. The first click or typing on a site asks you:
  *Let AGX click the button “Sign in” on github.com?* — **y** once, **a** for
  that site for the rest of the chat, **n** no. In the web app the question is
  a card with Yes / Always / No; on Telegram, buttons. In auto mode
  (<kbd>Shift</kbd>+<kbd>Tab</kbd>), and on WhatsApp with auto-run on, it does not ask, with one exception: a step that pays, hands out
  access, or sends or deletes something. Sending and deleting go ahead when your message asked for it ("send ada a mail"); paying and
  access are always asked. With `agx exec --yes` it does not ask.
  Plan mode only reads.
- **No passwords.** It refuses to type into password fields. Sign in yourself:
  `agx browser show` puts the browser on your screen, you sign in, and the
  sign-in is kept in its profile for next time.
- **Money, messages, posts:** such a button is recognised by its name, and the question shows what would be sent.
- **Tests, quizzes and graded forms** (Google Forms, Microsoft Forms, Moodle and
  Canvas quizzes, Quizizz, Kahoot, HackerRank tests and the like): it reads them,
  so it can help you study, but clicking and typing there are refused.
- **Not your network.** It does not open pages on this machine, your LAN or
  your tailnet, so a page it reads cannot steer it to your router or your local
  services and carry what it saw back out in a link; tabs on such pages are not
  read either. Set `AGX_BROWSER_LOCAL=1` to allow them (to test a web app you
  are building on localhost). AGX's own dashboard is never opened.
- **Routines** (nobody watching) ask your phone before clicking or typing, when
  Telegram is set up; otherwise they only read.

## Watch it, sign in, take a look

```bash
agx browser                 # running or not, its tabs
agx browser show            # on your screen: watch it work, or sign in to sites yourself
agx browser hide            # out of sight again (inside agx the open tabs come along; from the shell it closes)
agx browser open <url>      # what the assistant would see on that page
agx browser shot [--full]   # a screenshot of the current tab, drawn in the terminal
agx browser close
```

The same as `/browser …` inside `agx`. On Telegram, `/shot` sends you a picture
of what the browser shows; screenshots the assistant takes appear in the web
chat under its steps and are sent to your phone.

## One browser for everything

The browser runs as its own Chromium process with its own profile in
`~/.agx/browser` (separate from your everyday browser), and every part of AGX
connects to it: the terminal, the web app, the phone and routines share its
tabs and sign-ins. A hidden browser that nobody has used for 15 minutes closes
itself (`AGX_BROWSER_IDLE`, seconds), and a hidden browser ends with the AGX
process that started it, however that process ends. One you asked to see
(`agx browser show`) stays until you close it.

It uses the Chromium or Chrome you have installed (`chromium`,
`google-chrome-stable`, … or `AGX_CHROMIUM=/path/to/chrome`) and the Python
`playwright` package (`pip install playwright`; no browser download needed).
Without them the browser tool is simply not offered.
