# LANShare web app

This browser version is a separate web interface for sharing files through a link. The existing PySide6 Windows desktop app remains available in the parent folder.

## Vercel deployment

This is a static HTML, CSS, and JavaScript site. In Vercel, import the GitHub repository and set:

- **Root Directory:** `LANShare/web`
- **Framework Preset:** Other
- **Build Command:** leave blank
- **Output Directory:** `.`

Or deploy this folder with the Vercel CLI:

```powershell
vercel .\LANShare\web
```

The resulting HTTPS URL can be shared with senders and recipients. Each deployment or Git push connected to Vercel will publish the latest version.

## How sharing works

The site is hosted on Vercel. Its PeerJS browser bundle is self-hosted with the site. PeerJS Cloud helps the browsers find each other, then WebRTC attempts a direct encrypted connection and sends file data between the two browsers. LANShare does not upload file contents to Vercel. Both people must be online and keep the page open while sharing. Some restrictive networks need a TURN relay; this build does not include one.

Choose a save folder before receiving if your browser supports the File System Access API. Otherwise, files are assembled in browser memory and offered as downloads, so large files need enough available memory.
