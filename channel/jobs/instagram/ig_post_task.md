Browser choice: if more than one Chrome browser is connected, select the Linux one (this container, deviceId
{{DEVICE_ID}}) before anything else; never use the Windows browser (the owner's own PC).

Use the Claude in Chrome browser tools. The user (owner of the Instagram account @{{HANDLE}}) explicitly asked
you to publish their own cartoon film as an Instagram Reel on instagram.com, in this Chrome.

Files (in /home/agent/workspace):
- Video, full quality: /home/agent/workspace/{{SLUG}}-ig-full.mp4 ({{FULLMB}} MB, vertical 9:16, {{SECS}} s, with sound)
- Smaller copy of the same video: /home/agent/workspace/{{SLUG}}-ig.mp4 ({{MB}} MB)
- Cover image: {{COVER}} (a 9:16 JPEG {{COVER_IS}}; "none" means there is no cover file)
- Caption: /home/agent/workspace/{{SLUG}}-caption.txt (read it with the Read tool; use it exactly, including
  line breaks, emoji and hashtags)

Steps:
1. Open https://www.instagram.com/ in a new tab. Confirm the logged-in account is {{HANDLE}} (check the profile
   link / avatar menu). This browser is also signed in to other accounts: if another one is active, switch with
   More > Switch accounts (accounts already in the list only) and check again. If {{HANDLE}} is not in the list, or
   you are not logged in, STOP and report. Never post from any other account.
1a. Duplicate check: open {{PROFILE_URL}} and look at the posts/reels. If one of them is
   clearly this same story (its caption starts like "{{FIRSTLINE}}", or it is obviously the same cartoon), do NOT
   post. Print the word ALREADY_POSTED and the existing reel's URL, and stop.
{{UPLOADSTEP}}
3. If asked, choose that videos are shared as Reels. In the crop step choose "Original" so the 9:16 frame is not
   cropped. Do not add music, filters or trims. Cover: if a cover option is shown, and it offers "Select from computer" /
   upload, upload the cover image file with the file-upload tool (only if the cover file is not "none"). If it only
   offers frames, pick the frame at about 1 second {{FRAME_HINT}}. Otherwise keep the default.
4. Paste the caption exactly. Leave location, collaborators and tags empty. Do not add more hashtags. Keep comments as default.
5. Check once more that the account shown in the dialog is {{HANDLE}}; if it is not, discard and STOP. Click Share. Wait until Instagram says the reel has been shared.
6. Open the profile {{PROFILE_URL}} (Reels tab) and get the URL of the new reel.

Note: an earlier attempt had the dialog reset to the empty "Create new post" screen after the
Edit step; If the dialog resets before Share, simply start the
Create flow again from step 2 (up to 3 times in total). Wait for each screen to finish loading before clicking.
Before uploading, note the number of posts on the profile so you can confirm afterwards that exactly one was added.

Rules: post exactly once. If anything fails after Share was clicked, do NOT post again; report instead. Do not
change any account settings, do not delete anything. If a login, password, 2FA, captcha or anything unexpected
appears, STOP and report what the page says.
Report: whether it was shared, the reel URL, and anything that did not go as described.
