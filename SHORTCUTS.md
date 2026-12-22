> The PhotoBridge iPhone app replaces this route from version 0.6. It still works, but is no longer developed.

# PhotoBridge 0.4 — Apple Shortcuts incremental backup pilot
No Android update needed. Install Windows 0.4 over 0.3 after exiting the tray app. Existing settings/library/database remain in place.

1. In Windows PhotoBridge Settings, select your existing SMB incoming folder (e.g. D:\PhotoBridge\Incoming) and a separate permanent master library. Enable "Monitor incoming folder automatically" and "Enable Apple Shortcuts backup index". Wait for a scan or click Refresh backup index. If historical backups have not been imported into PhotoBridge, use Library → Import library → Hold (recommended) first; this creates verified archive entries without sending old photos to the Pixel.
2. The app creates two folders inside Incoming: PhotoBridge-Control and PhotoBridge-Uploads. The control folder contains backup-index.json, an atomic snapshot of verified archive SHA-256 hashes and a per-hash filename/size/kind map. It does not contain private paths, credentials or GPS metadata. The generated_at timestamp is the last publication time. If the index is stale, do not assume unattended backup is running.
3. Temporarily disable your existing charger/Wi-Fi automation for the old shortcut; retain the old shortcut itself. Create the new manual pilot below. Select the two SMB locations in the editor once, just as with the successful Save File test. Do not select the Windows drive-letter path in iOS; browse the SMB share.
4. Take three new test photos (include a HEIC or video when feasible). Wait for Windows to generate an index. Run the pilot, then wait for Windows to scan and publish an updated index. Confirm that the files appear in Library and that their hashes appear in backup-index.json. Run the pilot again: those exact files should now be skipped. A file that appears under PhotoBridge-Uploads but never in the Windows library or index likely has a hash mismatch or incomplete transfer; do not treat it as backed up. Check the Windows Activity page.
5. Test the locked/charging automation again only after the manual pilot succeeds. Do not use this pilot as the sole full-library backup: its 3 newest items are intentionally limited. Next version will expand to rolling date windows and periodic broader reconciliation. A timestamp alone is not a reliable cursor for older imported items, and any cursor must advance only after server verification. Keep your existing backups and do not delete originals.

## Prompt for Apple Intelligence in Shortcuts
Create a NEW shortcut named PhotoBridge Incremental Test. Do not change or delete my existing working PhotoBridge Backup shortcut.

Use only native Shortcuts actions, no external APIs, iCloud, or AI calls during execution.

Read the existing backup-index.json from the fixed SMB folder Incoming/PhotoBridge-Control. Use Get File from Folder and Get Dictionary from Input. Ask me to select the fixed SMB folder during editing, not when the shortcut runs. Read the dictionary's hashes list. If the file is unreadable, invalid, or schema is not 1, stop. Do not assume an empty list if the index cannot be read.

Use Find Photos, all photos and videos, newest first, limit 3 for this test. Repeat with each item. Use Generate Hash with SHA-256 on the actual Repeat Item media/file bytes, not its filename or text metadata. Convert the resulting hash text to lowercase. If it is present in the hashes list, skip the item.

If it is missing, create a new subfolder in the fixed SMB Incoming/PhotoBridge-Uploads destination. The subfolder name must be the exact 64-character lowercase SHA-256 hash followed by a hyphen and a unique numeric random suffix. Choose the PhotoBridge-Uploads folder during editing. Save the original Repeat Item, not the hash text, into that newly created folder. Use the created folder as the destination variable in Save File. Turn off Ask Where to Save, leave Subpath empty, disable overwriting, and preserve original filename and bytes. Do not use Convert Image, Encode Media, or Set Name. Do not save to the root Incoming folder.

Count the number of files whose Save File action succeeds. After all items finish, show ONE notification only if at least one file was uploaded: "PhotoBridge: X file(s) sent to PC; verification pending." Do not notify for each item. Never mark a file backed up merely because SMB accepted it. Only the Windows index can confirm it. Never modify or delete photos or existing files.

Keep the three-item limit. Do not create an automation yet. Show me the actions for review.

## Notes
The managed upload protocol verifies the expected digest from the folder name before adding the original to the archive. Partial or changed data is excluded from the transfer queue. Old direct-drop/Resilio folders are still accepted by the ordinary stable-file scan. The pilot does not automatically remove incomplete or duplicate staging copies. Do not repeatedly run it before the index refreshes. Verify format and byte fidelity on actual iPhone assets, including Live Photos and long videos. The Android app remains unchanged and delivery still does not imply Google Photos backup.
