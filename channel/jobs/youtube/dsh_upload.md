Upload ONE video to YouTube Studio as a PRIVATE draft with the browser tools. Do NOT publish anything and do not change any other video.
{{ACCOUNT}}
On a sign-in, verify or CAPTCHA page STOP and say so.

1. Open https://studio.youtube.com/channel/{{CHANNEL_ID}}/videos/upload?d=ud in the open Chrome (reuse the current tab). If a "Leave site?" box
   appears, accept it. If an earlier upload dialog is still open, close it first with its X (keep/save, never discard).
2. Click "Select files", then give the browser the file with your file-upload tool, using this absolute path on THIS computer:
   /home/agent/workspace/yt_dsh/{{SLUG}}.mp4
   (The file-upload tool needs the file chooser open first, so click "Select files" and then call the tool.)
3. Leave the title (it is the file name) and everything else unchanged. Visibility stays Private/draft. Do NOT click Publish.
4. Wait until the dialog shows the "Video link" under the preview (processing can take up to 3 minutes) and read the 11-character video id from it.
5. Close the dialog with its X ("Save and close" if asked: the draft must be kept, never discarded or deleted).
Finish with exactly one line: UPLOAD_ID <11-character id>   (or: UPLOAD_FAILED <what you saw>)
