# Phones, browsers, keyboard and screen readers

Deepcut needs Safari 17.5, Chrome 123 or Firefox 120, or newer: its colours use `light-dark()`. Older ones show the page without its colours.

## What is checked by itself

`tests/browsers.e2e.js` runs on every push in Chromium, Firefox and WebKit, the engine of Safari. It signs in as in the hosted version, opens every screen and the legal pages, and checks each one:

- **Sizes:** 320, 390, 760 (a phone held sideways), 820 and 1280 pixels wide. Nothing scrolls sideways by accident, no button is cut off, everything can be hit with a finger, and no field makes an iPhone zoom in.
- **Keyboard:** Tab reaches everything, and what has focus is marked and in sight, also above the message bar and in rows that slide.
- **Screen readers:** the rules of axe-core, in both themes: names, roles, order of headings, contrast. Lists say that they are lists, which Safari forgets for lists without bullets.
- **The hosted rules:** the page runs under the same Content-Security-Policy as from the real server.

`tests/hosted/test_accounts_page.py` signs in, signs out and deletes an account against the real server and database in the same three browsers, over HTTPS with the real cookies.

    npm install --no-save playwright@1.63.0 axe-core@4.14.1 && npx playwright install --with-deps
    node tests/browsers.e2e.js webkit                       # or firefox, chromium. SHOTS=folder saves screenshots
    BROWSER=webkit python -m pytest tests/hosted/test_accounts_page.py

## What only a person can confirm

WebKit on a computer is not an iPhone, and rules are not a person listening. Before opening Deepcut to others, go through this once:

On a real iPhone, in Safari:
1. Sign in with a code. Does the keyboard offer the code from the mail, and does the page stay in place when the keyboard opens?
2. Scroll the feed until Safari's own bar gets small. Is the bar at the bottom clear of the line for going home?
3. Hold the phone sideways. Is anything behind the camera?
4. Open a video and come back. Does YouTube's app open, and does Deepcut ask how it was?
5. Press the three dots on a video, then tap next to the menu. Does it close?
6. Set the largest text size in Settings. Can everything still be read?

With VoiceOver on the iPhone, and NVDA with Firefox on Windows if there is one:
1. Sign in without looking. Are the wrong code and its reason read out?
2. Go from video to video by heading. Is it clear what each one is, and how long?
3. Press Not for me. Is it clear that it is gone, and that Undo is next?
4. Move a slider in Your taste. Is its new value read out in words?

On an Android phone, in Chrome: sign in, press Good on a video, open one and come back.
