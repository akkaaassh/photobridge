# PhotoBridge iPhone API (protocol 2)

Implemented in `gateway.py`; `tests/test_iphone.py` shows every call working.

## Connection
- Pairing QR text: `PB2|<url>[,<url>...]|<sha256 of the certificate, hex>|<one-time code>`. The first URL is the home address, a second one is Tailscale.
- HTTPS with a self-signed certificate. Accept the server **only** if SHA-256 of the leaf certificate's DER bytes equals the fingerprint. Ignore hostname and chain. Never fall back to accepting others.
- The hub speaks HTTP/1.0 and closes each connection.
- If no URL answers, browse Bonjour `_photobridge._tcp` and pick the service whose TXT `fp` equals the fingerprint. Still pin the certificate.
- Every call except pairing needs `Authorization: Bearer <token>`. Errors are JSON: `{"error": "...", "code": "..."}`.

## Calls
| Call | Body | Reply |
|---|---|---|
| `POST /v1/pair` | `{device_id, name, code}`; device_id is 15-80 letters, digits or hyphens, and stays the same across reinstalls (Keychain) | `{token, protocol, role, hub}` |
| `GET /v1/status` | | `{ready, hub, files, assets, duplicates, last, pending}`; `ready:false` means the library drive is missing |
| `POST /v1/heartbeat` | `{free_bytes, battery (0-100 or -1), waiting}` | same as status |
| `POST /v1/check` | `{items:[item, ...]}`, up to 500 | `{states:{sha: state}}` |
| `POST /v1/upload/begin` | one item | `{state, offset}`; if state is `upload`, send bytes from offset |
| `PUT /v1/upload/<sha>` | raw bytes, headers `Upload-Offset` and `Content-Length` | `{state:"upload", offset}` or `{state:"archived", result, offset}` |

**item** = `{sha, size, name, asset_id, resource, captured_at, origin}`
- `sha`: lowercase SHA-256 of the exact bytes being sent.
- `name`: original filename with extension.
- `asset_id`: `PHAsset.localIdentifier`.
- `resource`: photo, video, pairedVideo, alternatePhoto, fullSizePhoto, fullSizeVideo, fullSizePairedVideo, adjustmentData, adjustmentBasePhoto, adjustmentBaseVideo, adjustmentBasePairedVideo.
- `captured_at`: ISO 8601 with offset.
- `origin`: optional. `camera` (joined the library right after it was taken), `screenshot` (also screen recordings) or `added` (AirDrop, downloads, other apps). Only the owner's own camera captures go to the Pixel; everything is archived. Any other value counts as `added`. Without it, the PC judges by the camera details in the file alone.

**state**: `missing`, `archived` (verified on the PC, in the library or in an old backup folder the owner chose to match against), `on_pixel`, `confirmed` (the owner checked Google Photos), `deleted` (the owner deleted it on the PC: no tick, and do not send it again. `upload/begin` answers 400 with the reason).

## Errors
| Status | Code | Do |
|---|---|---|
| 401 | | Pairing is gone: ask the user to pair again |
| 409 | `offset` | Continue from `offset` |
| 409 | `begin_required` | Call begin again |
| 409 | `busy` | Wait a few seconds and retry |
| 409 | `checksum_mismatch` | Export the file again and start from 0; after 3 failures show it as a problem |
| 400 | | Unsupported file: show it, continue with the next |
| 503 | | PC library missing or full: stop and show the message |

Send chunks of about 8 MB. Use a 10-minute timeout, because the PC hashes the whole file after the last chunk. Only a reply of `archived`, `on_pixel` or `confirmed` may produce a tick.
