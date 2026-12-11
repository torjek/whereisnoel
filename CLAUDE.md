# whereisnoel

A one-page site: a map of Southeast Asia with an X for every place Noel has
posted from, joined by a dashed line in order, and Noel's latest photo pinned
to the last X. Served by GitHub Pages from `site/`.

This repository is public. Noel cares about privacy, so the rules at the end
come first, every time.

## Posting a photo

Noel sends a photo and a short caption. To post it:

1. Find the original file Noel sent (not a screenshot of it). Leave it where it
   is: never copy an original photo into this repository.
2. Queue it:

       python3 tools/post.py /path/to/photo.jpg --caption "Noel's caption"

   - The script reads the location from the photo, rounds it to 0.1° (about
     11 km), names the country, strips all metadata, re-encodes the image and
     writes `queue/<id>.age`, encrypted so only the publish workflow can read it.
   - "the photo has no location": ask Noel where it was taken, then add
     `--at LAT,LON` (the town centre is fine).
   - `--place "Hoi An, Vietnam"` only if Noel asks for a named place; by default
     the site shows just the country.
   - HEIC photo and "pillow-heif" missing: `pip install pillow-heif`. No `age`
     command: `apt-get install -y age` or `pip install pyrage`.
   - To look at the cleaned image first: `--preview /tmp/preview.jpg` (outside
     the repository), or `--dry-run` to change nothing.
   - Several photos at once: queue them oldest first.
3. Commit only the new queue file and push:

       git add queue/<id>.age
       git commit -m "Queue post"
       git push

4. Tell Noel what will show (country, rounded coordinates, date, caption) and
   when it goes live (the script prints it, in UTC).

The publish workflow (`.github/workflows/publish.yml`) runs every 30 minutes.
Once a queued post is at least 6 hours old it decrypts it, adds the photo to
`site/photos/` and the post to `site/data.json`, commits, and deploys. Posts
therefore appear 6 to 7 hours after Noel sends them.

## Changing or removing posts

- Cancel a post that is still queued: `git rm queue/<id>.age`, commit
  "Remove queued post", push.
- Take down a published post: remove its entry from `site/data.json` and its
  file from `site/photos/`, commit "Remove post", push. It stays in git history;
  tell Noel that only a history rewrite (force push) removes it completely.
- Edit a caption: change it in `site/data.json`, commit "Edit caption", push.

## How it fits together

- `site/` is the whole website: `index.html`, `style.css`, `app.js`,
  `map-data.js` (pre-projected Natural Earth map, built by
  `tools/build_map.mjs`), `data.json` (all posts, oldest first) and `photos/`.
  The page shows every post as an X but only the newest photo.
- `tools/post.py` queues a photo. `tools/release.py` publishes due posts (the
  workflow runs it with the `AGE_SECRET_KEY` secret). `tools/jpegcheck.py`
  refuses any JPEG that still carries metadata; the deploy runs it on every
  photo. `tools/recipient.txt` is the public encryption key. Deploys decrypt
  `tools/keycheck.age` to confirm the `AGE_SECRET_KEY` secret matches it. After
  replacing the key, re-create that file:
  `printf whereisnoel | age -R tools/recipient.txt -o tools/keycheck.age`.
- Preview locally: `cd site && python3 -m http.server`.
- If the workflow stops running after a long quiet spell (GitHub pauses
  scheduled workflows in public repositories after 60 days without commits),
  queued posts wait. Ask Noel to open the Actions tab, pick "Publish" and click
  "Enable workflow".

## Privacy rules

- Never commit an original photo, EXIF or GPS data, exact coordinates, Noel's
  full name, email or anything personal. Only `site/`, `queue/`, `tools/`,
  `.github/` and this file belong here (`.gitignore` enforces that).
- Every photo in `site/photos/` must pass `python3 tools/jpegcheck.py`.
- Never publish a post sooner than 6 hours after Noel sent it. Do not lower
  `--delay-hours` or work around the queue.
- Commit messages are short and plain ("Queue post", "Fix layout on phones").
  No trailers, no co-author lines, no links, no session URLs, no names or
  places. Noel asked for nothing unnecessary to be exposed on GitHub.
- Workflow logs are public: never print a caption, place or coordinate in them.
- The site makes no requests to other servers: no analytics, no fonts or
  scripts from CDNs, no map tiles. Keep it that way.
