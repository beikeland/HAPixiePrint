# Envelope Merge

1. **Template**: drop your envelope SVG on the Template box. Text labelled `A1`, `A2`, ... (Inkscape
   object label) receives the address lines, a rectangle labelled `Stamp` receives the stamp.
2. **Addresses CSV**: `FirstName,LastName,Address,CountryCode` (or the older `First Name,Last Name,Location`).
   Check the highlighted rows and edit lines directly in the table.
3. **Stamps PDF**: the La Poste sheet. Each artwork appears as a design card. Drag a design onto a
   country, or click a design and then a country. A country box turns red if it needs more stamps than
   the design has. To test a stamp bought for another country, drop its design on the other country.
4. **Generate PDF**, then print it from Preview at 100% / Actual Size, auto-rotate off.

Fonts: put font files (e.g. Avenir Next) in the app's `fonts` folder (`addon_configs/<id>_envelope_merge/fonts`
via the Samba or SSH add-on), then restart the app.

First start downloads the libpostal address model (about 2 GB) into the app's data; the status line at
the top shows `parser: downloading` until it is ready.

## Printing over IPP

In section 5 enter the printer address (hostname such as `epson5de1d1.lan`, or an IP) and press **Query**.
The app asks the printer what it supports (PDF, paper sizes, trays, scaling, margins) and fills the pickers.
Always start with **Print C6 test pattern** on a cut sample, then one envelope, then the batch.
Hostnames are resolved through your router's DNS; `.local` (mDNS) names usually do not resolve from inside
the app, so use the `.lan` name or a fixed IP. The settings sent are `print-scaling`, `media-col`
(size, type, source) and `orientation-requested`; a printer may ignore some, and the job result says which.
The PDF download in section 4 remains available as a fallback.

## Templates, printers and profiles (menu in the top-left)

- **Templates**: every SVG you add is kept in the app's config folder (`templates/`), with a thumbnail, size and
  number of address lines. Click a thumbnail to use it. Names come from the file name; adding a file with the
  same name replaces it. Old single-template installs are migrated automatically as "Default".
- **Printers**: add as many as you like by name and address (`epson5de1d1.lan` or `ipp://host/ipp/print`).
  Pick one in section 4 and press Query to see what it accepts.
- **Profile**: a template + printer + rotation + safe margin + print settings (paper, type, tray, scaling,
  format, orientation). *Save* updates the current profile, *Save as new* makes another. Switching profile
  loads everything and queries its printer.
- **Stamps**: the app remembers every stamp you upload (by SD number), its design, weight limit and expiry.
  Each upload that contains new stamps becomes a *batch* (rename it by clicking its title). Which country a
  design is for is decided per batch, so the same artwork bought for another country later is not mixed up.
  Assignments are remembered. Stamps are spent when you print through IPP, or when you
  generate a PDF with "Mark stamps as used" ticked. Addresses without a matching stamp are held back; the
  rest are still produced. The weight of the batch (and per-address overrides) picks the lightest stamp that
  is heavy enough.

## People

After you generate or print, the app remembers each address you mailed (the text from your list, what the
cleaner produced, and the lines you approved including hand edits). The next time you upload a list it
recognises people loosely (case, accents, word order and typos in names do not matter if the postcode and
house number agree) and shows what happened:

- **from history**: same name and same address text; your earlier approved lines are reused.
- **changed**: the address text is different. The new text wins, but edits you made by hand are kept where the
  new text did not touch the same line (like a git merge). A real clash is shown as *conflict* with buttons
  *keep yours* / *use new*.
- **Possibly ...**: a similar name at the same postcode and house number; press *same person* to link them.
- **new**: nobody like this before.

Menu > People lets you export or forget remembered people.
