HELLDIVERS DISCORD RPC (UNOFFICIAL)

Shows your planet, enemy, mission and difficulty on Discord by reading the
text on your screen. Everything it needs is in this folder.

SETUP (once)
Open "Helldivers Discord RPC (unofficial).exe" with the Discord desktop
app running. If you have the zip instead of the single file, extract all of it first.
If Windows says it protected your PC, that is because the app is not signed.
Only go on if you got it from someone you trust.

The single file puts the app in your own AppData\Local folder the first time
("Open folder" in the Settings tab shows it). To remove it, use
"Helldivers Discord RPC (unofficial)" in the Windows list of installed apps.

That is all. The Discord application with the title and pictures is built in.

YOUR OWN DISCORD APPLICATION (optional)
For your own title or pictures: open the Settings tab, create an application at
discord.com/developers/applications, and add the files from the "pictures"
folder under Rich Presence, Art Assets. Keep each name the same as its file,
without .jpg or .png. Then paste the Application ID in the Settings tab and
press Save ID. Leave the box empty to use the built-in one. You never need a
bot, token or secret, so never paste or share one of those.

Coming from an older zip? Copy your config.json into this folder. The app was
called "HD2 Discord Status" before.

USE
- Set the game to borderless window.
- English works best. French, German, Spanish, Italian, Portuguese and Polish
  should work too, with the mission name in your own language. Wins and losses
  need the titles of your results screens in lists/phrases.txt. In other
  languages only the squad, difficulty, time left and enemy are read during
  missions.
- Look at a planet or mission in the game. The status follows a little later,
  because Discord limits how often it can change.
- Ctrl+F8 reads the screen right away.
- The number of players is read during missions and on your ship. Ctrl+F9 changes it by hand:
  1, 2, 3, 4, then 1 again.
- During a mission Discord counts down the time left. On your ship it shows the
  ship's name and your wins and losses. Turn each off in the Settings tab.
- The status follows the language of the game where it can tell which one it is.
  Pick another one in the Settings tab. Russian, Japanese, Korean and
  Chinese have to be picked by hand. Each language has its own lines in the
  lists folder, for example lines-de.txt for German.
- "Fun lines" replaces "Fighting Automatons" with a line from lists/lines.txt.
  Edit that file to add your own.
- Wins and losses are counted from the results screen, starting at 0 each time
  you open the app. Correct them with the - and + buttons.
- To change those keys, click them in the Settings tab and press the new
  ones. Delete turns a key off. Other programs can't use a key while it is set.
- If something is wrong, pick the right value in the app.

YOUR OWN PICTURES
Upload any picture as an asset (1024 x 1024 works best). Then open
lists/planets.txt and put its asset name after the | for the planets that
should use it. Restart the app.

IF IT MISREADS
- Leave the game on that screen for a few seconds, then press "Save
  last reading" in the Settings tab. last_reading.txt lists everything the app read. It can contain
  player names or chat, so check it before you share it.
- New planets go in lists/planets.txt and new missions in lists/missions.txt.
- lists/phrases.txt has the words for ship, mission, win and loss screens.
- after_mission.txt holds the text of the last screens after a mission, to fix
  win and loss counting. It stays on your computer and can contain player names.
- Errors are written to hd2_status.log.

WHAT IT TOUCHES
It checks window titles and takes pictures of the game window while that
window is in front. It does not open the game's process, read its memory or
change its files. Pictures of your screen are not saved or sent anywhere.
Arrowhead has not approved this app, so using it is your own choice.

The source code is in the "app" folder. The planet pictures and icons were
drawn for this app and are not from the game. The text reading models are from
the PaddleOCR project (Apache License 2.0); read_text.onnx was cut down to
European characters.
