# Changelog

What changed in each version of ZPDF. The newest is first; each section is
also the notes of its release on
[ZPDF-releases](https://github.com/Tempura-446/ZPDF-releases/releases).

## 3.8.1

- **Connect Phone and the search for network scanners no longer hang on some Macs.** To find its address on the Wi-Fi, ZPDF asked for the computer's own name, and where nobody on the network knows that name, a Mac can look for it for a long time. ZPDF now waits a second at most and goes by the network in use. In 3.7.3 and 3.8.0 the switch in Connect Phone could stand still because of this.
- **Android, blacking out text**: what other programs had attached unseen to the remaining pages is taken out of the new file too.
- Under the hood: the code for e-books and for finding form fields is in smaller files now, a test compares the texts of all five languages, and PDF to Word and PDF/A have speed limits that are checked with every change.

## 3.8.0

The interface upgrades from the audit: what you use most is easier to reach, the words are everyday ones, and the Android app has a light look and speaks five languages.

**If you blacked out words with an earlier version and gave the file to others:** ZPDF's check could say that nothing was left while the words were still in the address of a link, in the name of a comment's author or in a description for screen readers. Nobody sees them on the page, but they can be found. Run the Redact tool on it once more with the same words and tick "Clean hidden places too".

Reader:

- **Edit has its own button.** Edit text, Edit pictures, Links and Redact were three clicks deep.
- **The "…" menu is short**: 13 rows instead of about 40 and the tools; the rest is in five groups.
- **New keys**: Ctrl+Tab goes to the next document, Ctrl+W closes it (in ZPDF's own window), Ctrl+O opens a file on every page. A line or a note you're still typing is kept when you close or save quickly; it was lost.
- **Calmer**: opening Edit, Annotate or Find leaves the file panel and the zoom as they are where there's room. The toolbar fits every window, and Manga Lens fits small ones and can always be closed.

Redact (`redact.py`):

- **"Clean those too"**: after Black out, ZPDF says where the words still are without being seen (title, keywords, form values, comments, links, descriptions, attached files), and one button takes them out of there. Undo brings them back. On the command line: `--clean-hidden`.
- The reader says when the words can still be read on other pages, and marks them there.
- **Words left only in hidden places or bookmarks are found too.** A file that shows them on no page got "nothing found".
- Blacking out phone or ID numbers no longer always ends in a warning, and "Anna" isn't found inside "Savannah" any more.

Everywhere:

- **One main colour**: the button that does the work is the same red on every page; teal marks what's chosen.
- **Everyday words** instead of technical names, in all five languages.
- **Settings count at once**: no Save buttons, and what can't be kept is said there. The key of a translation service stays with its address: choosing another service removes it, so that it's never sent there.
- **Large screens are used**: the page is in the middle, and a tool's options stand beside its files.
- **Bookshelf**: books are named by their titles, also in "Continue reading" and when words are found inside them. Titles that a program made up ("untitled") aren't shown. Every button on a card works by keyboard, and the chosen filter is announced.
- **The page a phone gets from Connect Phone** says in plain words what it does, has larger buttons, and says what to do when the computer can't be reached.

Android:

- **Light and dark**: the app follows the phone, or what you choose in Settings.
- **English, German, Spanish, French and Chinese**: like the phone, or chosen in Settings; both count at once and lose nothing.
- **The reader's tools** are a grid of icons with their names. While you mark, "Done" is always in reach. No name is cut off on a narrow phone.

## 3.7.3

An audit of the whole of ZPDF 3.7.2 (the app, its tools and the Android app) found 25 bugs; fixing them brought up a few more. All are fixed here.

**If you used the Android app to delete pages, take pages out or black out text, and gave the files to others:** the old pages could still be in the file when a page you kept has a link or a note. No reader shows them, but they could be dug out. Do it again from the original, with this version or on the desktop. Files made with the desktop app aren't affected.

Android:

- **Removed pages are really gone (`PdfPageCopy.kt`)**, and the finished file is searched for them before it's saved. Pages taken out keep fonts and pictures they share with the rest of the document; some lost them.
- **Back and the close button ask before they throw away** scanned pages or what you drew, typed or covered; dark mode, split screen and Android closing the app in the background keep them.
- **A password stays on a protected PDF** when you save marks, forms or page changes.
- **Typed text and watermarks keep every letter (`PdfLabel.kt`)**: "José" was saved as "Jos?".

Reader and Bookshelf:

- **Word files, pictures, CSV, web pages, e-books and comics opened in the reader work in every tool.** The file panel and the Recent list called them unreadable and offered to repair them.
- **Add text, Draw and Highlight use the colour and size the bar shows.** They were black, or yellow, until you picked a colour again.
- **The measuring and drawing bars fit your window.** On a laptop the list of measurements, Delete and Close were off the screen. What has no room is now behind "More" or "Style". Save, Undo and Scale are no longer cut either.
- **Connect Phone works in the installed app**: a switch in its window lets phones on your Wi-Fi in. It's off until you turn it on, and off again at the next start.
- **Edit text with several paragraphs** (Shift+click on a second one) wrote some words twice, and dropped what you had typed in the first. A click on a paragraph's short last line opens the whole paragraph.
- **How far you've read** starts at 0% and ends at 100%; a file of one page isn't "finished" because you opened it. A book opens again at the place where you stopped, not at the start of the chapter, and stays there when you highlight something or change the letters.
- **Book View**: no "null" above a book without a cover, the page counter no longer covers the chapter buttons, and the buttons and keys for pages rest while the book is open.
- **Bookshelf**: no broken pictures while covers load, and the hint on an empty shelf has room.
- R pressed just after clicking another tab turns that tab, also when it takes a moment to open.

Tools and files:

- **Deleting, extracting and splitting pages** works in magazines and journals with reading paths ("articles"), and a picture that only a removed page shows leaves the file with it (`core/pagecopy.py`).
- **Redact also cleans and checks the hidden description kept inside pictures** (`redact.py`).
- **Text comments brought in from a file keep their colour** (`comments.py`).
- **Comparing two sets of sheets** always gives a result, also when sheets were only added or removed, or nothing changed (`sheetsets.py`).
- **Save** works for very long file names, keeps coloured tags on a Mac and a link that leads to the file, and is safe if the power fails at that moment. Files made by the tools on a Mac or Linux can be read by others as usual (`engines.py`).
- **For administrators**: updates come from the folder set by the rule "Offline update channel folder", which did nothing so far.
- An odd search can't freeze the app any more, a wrong file chosen as language pack is explained, and messages name files without a stray slash.

## 3.7.2

A second review, this time of 3.7.1, found 11 bugs; fixing them brought up four more. All are fixed here.

**Four things to look at if you used an earlier version and gave the files to others.** In each case no reader shows what stayed, but it could be dug out of the file. Do it again from the original:

- **Redact and Crop with removal could leave the whole photo in the file (`resourcelists.py`)** when several pages of a document share one list of pictures, as some programs write it. The check at the end said "clean". None of the 174 files of our test set is written that way.
- **Photos and words inside a fill pattern or a transparency mask (`redactcontent.py`, `trimcontent.py`)** stayed whole too. They are blackened or cut now. A repeating pattern that can't be cut turns the page into a picture (Redact), or ZPDF tells you that it is still there (Crop).
- **Deleting, extracting, splitting or merging pages (`core/io.py`)** left a removed page in the file if a button of a form on another page leads to it. Splitting a set of drawings into sheets did the same with sheets that link to each other (`sheetsets.py`).
- **"Make safe" and the safety check didn't see a program attached to a picture, a comment or a part of the text (`risks.py`)**, only those attached to the document or a page. Redact's check looks into such files as well now.

Crop:

- **By margins (`core/geometry.py`)**: a password-protected file couldn't be cropped, and on a page that is turned the margins came off the wrong sides.
- **With removal**: choosing pages in the app always failed. When something goes wrong no file stays behind that looks cropped but still has everything in it (`crop.py`), and form fields that aren't seen on the page, which a form may reckon with, are kept.

And:

- **Redact** could make a picture disappear in a second place on the same page (`redactcontent.py`).
- **Print fixes**: a cropped page that was made the usual size showed again what had been cropped away (`preflight.py`).
- **Convert to CMYK with a colour profile** left pure black in pictures no longer pure (`imaging.py`).
- **Translate side by side**: layers that are switched off showed in the translated half (`pipeline.py`).
- **Make fillable** skipped lines to sign on whose caption begins with a star or a number, "*Signature of applicant" (`formdetect.py`).
- **Justified lines of two long words** near the top of a page fell apart in Word, web pages and e-books (`layout.py`).

## 3.7.1

A review of 3.7.0 found 17 bugs, all fixed here.

**Three things to look at if you used an earlier version:**

- **"Make safe" could leave a program in the file (`risks.py`)** when more than one part of the document named it, although it said the program was gone. Make such files again.
- **Crop with removal kept drawings that cross the edge whole (`trimcontent.py`)**, the part outside included, and said that everything was gone. They end at the edge now. What can't be cut (some dashed shapes, comments and form fields that lie across the edge) stays, and ZPDF tells you. If you cropped a drawing so that others can't see the rest, do it again from the original.
- **PDF/A made by 3.7.0 could change letters (`pdfafonts.py`)**: accented letters into others in some fonts, and upright Japanese, Chinese and Korean text could be missing or lie on top of itself. None of the 174 files of our test set was affected. Look over what you converted before you delete an original.

And:

- **PDF/A** no longer refuses files with some ordinary fonts, and removes a print setting it doesn't allow wherever that is written (`pdfafix.py`).
- **Crop with removal** no longer stops at tagged files that had parts deleted, and leaves no half-finished file behind when something goes wrong (`crop.py`).
- **Remove hidden data** took away a font if it was called "AF", and with it the text (`archive.py`).
- **A redline is protected** if either of the two files is; one with a protected original wasn't.
- **Translate**: with the translation on a page of its own after each page, the original was drawn over too; and where only the text of a page could be translated, it could come out sideways or off the page (`pipeline.py`).
- **Convert to CMYK** leaves colours alone that are CMYK already (`imaging.py`).
- **Redact** handles very large fax scans (`redactcontent.py`), and **Make fillable** finds tinted boxes that run off the left edge of the page (`formdetect.py`).
- **Web pages** keep the number of a list that begins with 0 (`webpage.py`).
- A release whose build failed is always reported, even if GitHub checks late (`follow_release.py`).

## 3.7.0

**Two things to look at if you used an earlier version:**

- **"Trim permanently" in the reader left everything it cut off in the file**, and often a blank page. If you trimmed something away so that others can't see it, do it again from the original.
- **"Remove hidden data" and "Make safe" could leave what they removed in the file's data** (an attached file, a comment, a script): no reader shows it, but it could be dug out. Make files again that you gave to others for that reason.

Fewer dead ends:

- **PDF/A without Ghostscript (`pdfafix.py`, `pdfafonts.py`, `icc.py`)**: ZPDF makes it from all 174 files of our test set by itself, and veraPDF, the reference checker, accepts every one. (3.6.0 made 141, of which 80 were accepted.) Fonts that aren't in the file are replaced by the nearest one with the same widths, CMYK colours stay what they are, and pictures from phones keep their colours. PDF/A-1, which allows no transparency, works for 128 of the 174. ZPDF's own check of PDF/A knows more of the rules, too.
- **Redact covers words fully when their font is missing (`redactcontent.py`)**: in a scan whose invisible text names a font that is neither in the file nor on the computer (mostly Chinese, Japanese and Korean scans, on a computer without fonts for them), the black bar over a word found by searching was only 3 points high. The word could still be read in the picture, and the check said "clean". If you redacted such scans by searching for words, look at them again.
- **Redact keeps pages as text (`redact.py`)**: tinted table rows, frames, faxes, CMYK pictures and Chinese, Japanese and Korean text no longer turn a page into a picture: 9 of 366 redacted pages did, instead of 137. Of a plain filled rectangle that a redaction covers in part, only that part is cut out now. False alarms in the check at the end are gone, and it is a good deal faster.
- **Make Fillable (`formfind.py`)** finds more of a scanned form, also when the page lies askew, and no longer puts fields on charts, contents lists, filled-in tables and footnotes: on 60 ordinary documents 285 fields instead of 826.

Nothing gets lost on the way (`carry.py`):

- **Deleting, extracting, splitting, merging and rearranging pages** dropped a document's layers (what was hidden then showed), the tags screen readers need, its own page numbers (i, ii, 1, 2...) and its language, and mostly attached files too. They stay now, as far as they are about the pages that stay. Split and Extract leave attached files out on purpose.
- **Several pages per sheet and booklets** keep bookmarks, layers, links and the title, and show text typed into a form.
- **Translation, print fixes and the comics translator** keep bookmarks, form fields, comments, attached files and the rest of the document.
- **Automatic filing that sets a title (`filing.py`)** removed a file's password, its bookmarks and its form fields. It changes only the title and the other details now, and leaves signed files alone.
- **What the reader makes from a protected file is protected too**: print fixes, a translated comics page, a redline and a summary of comments weren't.
- **Crop in the reader** keeps bookmarks, form fields and the title, takes what's trimmed out of the file and tells you where it can't. Crop margins can remove what is cut off as well.

Better text in Word, web pages, Markdown and e-books (`layout.py`):

- **Lists stay lists, with their own marks**: a bullet or number set apart from its text is read with it, "(b)" doesn't become "1.", and a phone number that begins with "(209)" isn't a list.
- **Justified lines of a few long words stay whole**; their words could end up in the wrong order.

Faster (a mixed file of 204 pages, four processor cores):

- **Text 5 s (was 12 s), Redline 4 s (8 s), tagging 10 s (18 s), Redact 15 s (19 s), PowerPoint 11 s (15 s)**, Remove hidden data, Make safe and Flatten 3 s (5 s). Fonts are read once per document instead of on every page (`engines.py`).
- **Pages full of photos** become a web page, PowerPoint file or e-book four to five times as fast, with the same result.
- Deleting, reversing, splitting and merging pages of a tagged file take two to three times as long as before (1.7 s instead of 0.6 s to delete): that is what keeping the tags costs.

And:

- **Undo works right after a change too (`reader-save.js`)**: Ctrl+Z was ignored while a change was still being written or the page was shown again, and of several quick presses some were lost.
- **After an update, ZPDF runs its new interface right away (`sw.js`)**: the first start after an update still showed the one before. This update is the last where that happens: close ZPDF and open it once more to have everything new.
- **The batch comics translator works again**: it failed every time.
- The time shown after signing is the one in the signature.
- `zpdf crop --remove` takes pages; an address that can't be found is said in plain words.
- **A release whose Mac file didn't get built gets it later by itself (`follow-release.yml`)**: GitHub sometimes has no Mac free for it.

## 3.6.0

The Android app starts again:

- **The Android app ended as soon as it was opened (`proguard-rules.pro`, `ZpdfApp.kt`)**, in every version since 3.2.0, when the tools it is built with changed: they took out a part that Google's library for scanning and text recognition needs before the first screen. **The app can't update itself while it doesn't open: download the new `.apk` below and install it over the old one.** Your library and settings stay.
- **One broken part no longer stops the app**: if that library can't start, only scanning, text recognition and pairing by QR code are missing; and the app also opens on phones where Android's WebView is off or being updated.
- **Every build is now started before it's published**: it is installed on an emulated phone, where it has to open, show a PDF, recognise its text and open the QR scanner.
- The name in the top bar no longer breaks in two on narrow screens.

Long files, much faster:

- **Many tools now use all processor cores (`workers.py`)** and read each page once. For a mixed file of 204 pages on a computer with four cores: PDF to Word 10 s (was 43 s), HTML 9 s (61 s), Markdown 7 s (66 s), EPUB 9 s (70 s), PowerPoint 11 s (46 s), Excel 7 s (18 s), Compare 4 s (19 s), Redline 10 s (20 s), finding bookmarks 5 s (17 s), pictures of the pages 6 s (16 s), tagging 21 s (28 s). 1,000 pages to Word take 52 s.
- **Compress is about three times as fast on long scans (`scanlayers.py`, `imaging.py`)**: 11 s for the same file (was 36 s), with exactly the same result.
- **A long file no longer needs several GB of memory**, and Cancel works at once. Short files are done as before.
- **More exact text in the same converters (`layout.py`)**: letters of fonts that aren't in the PDF no longer depend on what was read before, and fewer spaces are missing or too many in tables.

DXF drawings:

- **PDF to DXF reads more fonts (`dxf.py`)**: letters listed several at a time, or beyond the usual character range.

## 3.5.0

PDF to Word that keeps the page, and tools that check they did no damage:

- **PDF to Word keeps the page as it looks (`wordpage.py`, `docxwrite.py`, `drawn.py`, `grids.py`)**: page size, margins, columns, tables with their borders and shading, lines to write on, boxes, logos, watermarks, headers and footers stay where they are, as text and tables you can edit. On 60 ordinary documents the Word file has as many pages as the PDF for 59 (was 13); on 114 forms, for 113 (was 31). It is also quicker: 100 pages take 16 s (was 24 s). The pages were compared as LibreOffice shows them.
- **Choose text that flows to rework the text itself**: the converter of earlier versions is still there under that name (`--engine basic`). Scans with recognised text use it by themselves, and ZPDF says so. Where Microsoft Word is installed, ZPDF still uses it first.
- **Compress could turn some pictures black (`imaging.py`)**: logos and drawings with a colour table that is a little too long or too short. **If you compressed a file in an earlier version, look its pictures over.**
- **Tools that shouldn't change how pages look now check it (`looks.py`)**: Compress, Repair, Flatten, PDF/A, Remove hidden data, Make safe and Tag compare every page with the original. Compress puts the original pictures of a changed page back; otherwise ZPDF names the pages and saves nothing. It adds about 14 ms a page.
- **Arabic and Hebrew come out in the right order (`layout.py`)** in Word, HTML, Markdown and EPUB; their letters were in reverse order before. Side-by-side columns in these languages are still read left one first.
- **Bold, italic and spaces are recognised better** in the same exports: text a PDF draws twice, outlines or tilts to make it look bold or italic, fonts whose name says nothing, and words that ran together.

Measuring on drawings that lands on the right point, or says it isn't sure:

- **Points go exactly where the drawing has them (`linework.js`, `snap.js`)**: on the circle or curve itself, on the end of a line where the sheet cuts it off, and on the centre of circles drawn as many short lines. Lines that don't show (outside their frame, under a white box, see-through, on a layer that's off) are no longer snapped to.
- **The nearest point wins**: the end of a line further away no longer beats the line right under the pointer.
- **"±" when it isn't sure (`measuring.js`)**: with a whole sheet on screen, the two sides of a wall can be a few pixels apart. If another point was as likely, the hint says how many there are and how far apart, the magnifier zooms until you can tell them apart, and the measurement shows by how much it may be off. **Check** in the list zooms in on that point; Tab picks another one. Points placed by hand say so too, and so does setting the scale from a line.
- **Choose how finely to round (`measure.js`)**: from 1 cm to 0.01 mm, 1 inch to 1/64 inch, or 1 to 4 decimals of a foot. Automatic goes by the scale: 12.70 mm at full size instead of 13 mm, and small areas in mm² or square inches instead of 0.000 m².
- **No more stray fractions on house plans at 1/4" = 1' and 1/8" = 1' (`measure.js`, `linework.js`)**: AutoCAD and many other CAD programs put a PDF's points on a grid of 1/600 inch, so a room of 15' 0" measured 14' 11 15/16". ZPDF now recognises such a grid and shows the roundest length it allows. In a real set of plans at 1/4" = 1', 104 of 106 printed sizes come out as printed; it was 37. Totals, perimeters and areas follow, so they add up. The list says how far apart the PDF's own points are; choose a rounding yourself to see the length exactly as the file has it.
- **Scales and lengths written with ¼, ½ or ⅛ as one character** are recognised.
- **Two clicks on the same point are no measurement**, and a double-click no longer makes one of zero length.
- **The scale is checked against the dimensions written on the sheet (`dimensions.js`)**: ZPDF reads them (12'-6 1/2", 3.6 m, 3600), finds the line each belongs to and compares. The scale bar says "Checked: 14 dimensions", or that there weren't enough to check with.
- **Sheets printed smaller are put right**: when the title block says 1/4" = 1'-0" but the dimensions come out at 97% of that, lengths are worked out from the dimensions, and ZPDF says so. A scale you set yourself is never changed; you're told when the dimensions say otherwise and can take their scale with one click.
- **Sheets with several scales**: a plan at 1:100 with details at 1:20 is measured with the right one in each part, from the title under it or its own dimensions, and the list shows which was used.
- **A sheet without a scale gets it from its dimensions**, and more ways to write a scale are read: 1:1, 2:1, 1:2.5, 1" = 20'-0", 1/4":1'-0", Maßstab 1:50, Échelle 1:100.
- **Path, Area and Cut-out go round curves (`bends.js`)**: two points on the same circle or arc of the drawing are joined along it, so a curved wall or a round column needs only its ends, and its length and area are exact. **Curves** in the scale bar (or the C key) turns it off for a straight line across.
- **Measuring on scanned drawings (`scanlines.py`)**: on a scan there was nothing to snap to. ZPDF now finds the lines in the picture, to a fraction of a pixel and also when the sheet was scanned at a slant, and points snap to their ends and crossings as in any other drawing. It takes about a second for a big sheet. If the scan has recognised text, its scale is checked against the written dimensions too.
- **Stretched copies and scans measure right both ways**: paper is often a little longer one way than the other after copying. Set the scale from one dimension across and one up the sheet, and each length, area and angle goes by its own direction; where the written dimensions show the stretch, ZPDF uses it by itself and says so. A real set of plans, as slanted and stretched scans: 92 of 111 printed sizes come out within 1/8 inch once the stretch is put right; with points placed by hand, 20 did.
- **A scale you set is no longer taken for another file (`viewports.py`)**: PDFs made in the same second, such as the sheets a set was split into, often have the same identifier, and the scale set for one could be used for the other without a word.

DXF drawings that keep their curves:

- **Circles, arcs, ellipses and splines stay what they are, both ways (`dxf.py`, `curves.py`, `cadread.py`)**: DXF to PDF drew them as many-sided shapes (a circle's area came out 0.28% short, an ellipse's 1.12%), and PDF to DXF gave them back as loose lines. Now they are within 0.002%, and a slot or a rounded room comes back as one polyline with its arcs.
- **PDF to DXF also keeps dashed lines**, brings turned pages out upright, keeps the unit the PDF names, and puts text that the page doesn't show on a layer that is off.
- **DXF to PDF draws more of the drawing**: blocks inside blocks, mirrored blocks, hatch patterns (they were solid colour), holes in hatches, dashed lines, and text at its right size and place. A drawing in feet and inches that doesn't name its unit is taken as inches.

Closing the window:

- **ZPDF ends when its window is closed right after opening (`gui.py`)**: with the Edge or Chrome window, for example just after an update, it could go on in the background for a minute and a half.

## 3.4.3

An important fix for redacting by search, and fixes for forms, OCR packs and Android:

- **Redacting by search could cover the wrong words (`redact.py`, `redactcontent.py`)**: in some PDFs (those with characters that don't show, often in place of spaces) the black boxes landed on other words, the words searched for stayed readable, and the check afterwards could still say the file was clean. Words and numbers broken over two lines (`Alexan-` / `der`, `4929-` / `1234`) weren't found at all. Both are fixed. **If you redacted by search in an earlier version, look the result over, or redact the original again.** Boxes drawn by hand were not affected.
- **PDF to Word and sheet links (`layout.py`, `sheetsets.py`)**: words in the same PDFs keep their right place.
- **Make Fillable finds more (`formdetect.py`)**: scans with a stamp or page number printed on them, lines with a speck or a divider on them, and boxes whose edge is drawn as a frame. On scans it now finds 68% of the fields (was 66%), with 17% false ones (was 16%).
- **Make Fillable puts fields in better places**: not on logos, nor on lines that are hidden; grids of touching tick boxes stay tick boxes; "Date signed" is no longer a signature; and Tab goes along each row.
- **Dates in the form's own order**: a date field uses the order printed on the form, such as `(DD/MM/YYYY)`. Where none is printed and the page isn't on US paper, it takes any text.
- **Text in form fields follows the zoom in the reader (`reader-render.js`)**.
- **The OCR Tiny pack is used once installed (`ocr/models.py`, `models_manager.py`)**, also where an old download of Small is still there; that download can now be removed in Settings.
- **Android**: dropdowns in forms show what is chosen, and lists with several choices keep them when saved.

## 3.4.2

Fixes for Make Fillable in 3.4.1 (`formdetect.py`):

- **No fields where nothing is to be filled in**: beside short values such as `12` or `No` in a filled table (in a scanned one they can still appear), in the space above a table with many columns, or on top of the labels of a page with a full-page background picture.
- **Boxes keep their own field**: an "Address" or "Name:" box with room to write in no longer loses its field to an empty box of about the same size or smaller beside it.
- **Dates in parts**: the blanks for day, month and year no longer each ask for a whole date, and `__/__/____` gets all three at small text sizes too.
- **Names in the right order**: "Zip code", not "code Zip".

## 3.4.1

Make Fillable finds more on real forms, and ZPDF closes when its window does:

- **More fields found (`formdetect.py`, `formmarks.py`)**: on 527 pages of real forms, Make Fillable now finds 82% of the fields on digital forms (was 75%) and 66% on scans (was 60%). New: tick boxes and round buttons recognised by their shape, short blanks such as `__/__/____`, dotted lines and long labelled lines on scans, boxes with digit marks, and tinted boxes with a question in them.
- **Far fewer false tick boxes on scans**: 73 instead of 710 on the same pages. Letters such as O and D are rarely taken for boxes any more.
- **Tables**: a label cell now names the empty cell beside it instead of becoming a field itself.
- **A little slower for it**: about 68 ms for a digital file (was 34) and 129 ms for a scan (was 102). Opening a file is not slower.
- **ZPDF no longer lingers after its window is closed (`server/common.py`, `early-open.js`)**: a request that arrived just after the window's goodbye could keep it running in the background for up to 5 minutes.

## 3.4.0

Make Fillable v2, Faster Text Editing, Android Form Parity & SDK 37:

- **Borderless Shaded Form Detection & Smart Date Fields (`formdetect.py`, `forms/fields.py`)**: Make Fillable now detects modern borderless light-tinted input boxes (government, HR, and SaaS PDFs) with strict empty-interior and nearby-label guards so shaded headers, banners, and callouts never false-trigger; labels matching `Date`, `DOB`, `Date of birth`, `YYYY-MM-DD`, `DD/MM/YYYY`, or `MM/DD/YYYY` automatically receive `format: "date"` (without false-triggering on words like `Update`); and `forms.add_fields` row-bands vertical midpoints within 8pt under `/Tabs /R` so same-row fields of slightly different heights tab cleanly left-to-right.
- **~1.65x Faster In-Place Text Editing (`textedit/extract.py`, `textedit/rewrite.py`)**: Eliminated per-character `FS_RECTF` ctypes allocations, redundant `FPDFText_GetUnicode` FFI calls, and empty-cover checks across `_chars_in`, `_nearest_char`, `_space_fonts`, `_Page.expected`, and `_intact` (20-page edit wall-clock time: `~1.46s -> 0.89s`).
- **Android Form Parity & SDK 37 (`MobilePdfTools.kt`, `ReaderSheets.kt`, `build.gradle.kts`)**: Android's offline AcroForm filler now detects multiline text fields, automatically switches overflowing text fields to auto-fit `0 Tf` in `/DA` so long values never clip, renders native `Spinner` dropdowns for `choice`/`radio` fields, uses multiline `EditText` and `IME_ACTION_NEXT` navigation, and upgrades to `compileSdk = 37` with `androidx.core:core-ktx:1.20.0`.
- **Kokoro-82M INT8 ONNX Neural TTS (`tts.py`, `models_manager.py`)**: Switched default offline neural TTS downloads from fp32 (`kokoro-v1.0.onnx`, ~338 MB total) to INT8 (`kokoro-v1.0.int8.onnx`, ~115 MB total — ~3× smaller download and lower RAM with automatic fallback for existing fp32 installations).
- **Engine Refresh Track 3 Report**: Added `docs/superpowers/reports/2026-12-22-engine-refresh-track3.md` comparing current offline Translation, Manga AI, and Neural TTS stacks against 2026 permissive CPU-viable candidates.

## 3.3.2

Make Fillable Deep Performance Optimization (Digital & Scanned Forms):

- **3.4x Faster Scanned Form Detection (`formdetect.py`)**: Split page detection into PDFium extraction (`_extract_page`) and thread-safe pure-CPU analysis (`_analyze_page`) pipelined across cores via a bounded `ThreadPoolExecutor`, pre-sorted `_cells()` intersection lines for O(log k) `bisect_right` slices, filtered thick strokes early in `_segments()`, and replaced generator-expression twin dedup with explicit early-break loops (5-page 200 DPI scanned form: `1,535 ms -> 446 ms`, `89.3 ms/page`).
- **Faster Dense Digital Forms & Single PDF Parse (`formdetect.py`, `forms/_base.py`, `server/form_routes.py`)**: Reused `ctypes.c_double` buffers and skipped whitespace in `_chars()`, inlined the upright `turn == 0` transform in `_words()`, indexed words by vertical midpoint (`_WordIndex`) for O(log N) `_row_words()`/`_label()` lookups, reused the opened `pypdf` reader in `existing_fields()`, and added a pristine file-ID fast path on `/api/form/fillable` (dense 10-page 400-field form: `470 ms -> 287 ms`, `28.7 ms/page`).

## 3.3.1

Make Fillable Speed, Accuracy & Auto-Fit Overflow Fix:

- **No More Disappearing Long Text (`reader-render.js`, `reader.css`, `forms/fields.py`)**: Wired live binary-search auto-fit font sizing (`_wireAutoFitFields`) on auto-sized (`/DA 0 Tf`) `<input>` and `<textarea>` form fields so text longer than a box smoothly shrinks to stay visible instead of scrolling/clipping out of view (and grows back when shortened), defaulted multiline fields to auto-fit `/Helv 0 Tf 0 g` so saved/printed PDFs shrink overflowing text cleanly, and tightened `.annotationLayer .textWidgetAnnotation` padding and borders.
- **12.5x Faster Field Detection (`formdetect.py`)**: Added a C++ PDFium vector fast path (`_vector_lines`, `_underscore_lines`) that extracts stroked lines, rectangles, thin filled-bar rules, and nested Form XObject paths directly with 72 DPI ink-occupancy checks (`1,132 ms -> 90.9 ms` on a 5-page form), replaced the scanned-page fallback with SIMD bitwise-AND doubling erosion (`_runs_np`) and boolean NumPy slices (`_Ink`), and fast-pathed `_reading_turn` to reuse word lists.
- **Higher Field Accuracy (`formdetect.py`)**: Merged runs of 3+ edge-touching empty square cells (ZIP, SSN, Date comb boxes) into a single text field instead of separate checkboxes (`_merge_comb_boxes`), added below-line caption fallback in `_label` (accurately naming and typing signature/print-name lines), caught thin filled-bar rules and light-gray hairline borders (`luminance < 235`), and bridged stray specks on fill-line bands.

## 3.3.0

OCR Speed:

- **Table Pages Read ~7x Faster (`ocrtables.py`, `ocr/preprocess.py`, `ocr/runner.py`)**: Re-reading an unsure table cell used to run the full text detector on the cell, which scales a thin crop up to page size (~0.8 s a cell, up to 48 a page). One-line cells are now read by the recogniser alone on an ink-trimmed crop (~0.01 s); unsure readings and taller cells still get the full reading, and slivers between double rules and specked blank cells are skipped. Cells with two lines, faint cells and unsure readings keep the full reading. A ruled-table page went from 34.9 s to 5.0 s with no loss on the OCR score set (both phone-photo rows improved). Ruled-table detection's rule search is vectorised.
- **New Fast OCR Quality**: *Fast (quickest, slightly less accurate)* in Settings, the Make searchable tool, `zpdf ocr --quality fast` and the scan-watch API. It finds text on a 1280 px copy of the page (words are still read at full size) and skips the passes that run the detector again. About 1.7x faster a page than Standard, within 0.2 points of its accuracy on every OCR score row; a table page takes 1.7 s (20x faster than before). Standard stays the default. Report: `docs/superpowers/reports/2026-12-19-ocr-speed.md`.

## 3.2.1

Scanned-Table Word-Spacing Fix:

- **OCR'd Table Cells Keep Their Words Whole (`tables.py`)**: Converting a scanned, OCR'd table to Word or Excel could break words into fragments ("C op p er tubing" instead of "Copper tubing"). pdfplumber works out each character's font size of an OCR text layer from its text matrix, so neighbouring letters came out a few 1e-13 points apart, and the table reader treated every such difference as a new font size and split the word. Sizes that differ by rounding alone now count as one size, and the characters of a run share one size before words are formed.
- **CI Runs the Scanned-Document Tests**: The OCR job now also runs `tests/test_wordflow.py`, whose scanned-page tests were skipped by the main job (no OCR engine) and filtered out of the OCR job (`-k ocr`), which is how this slipped through.

## 3.2.0

Engine Refresh: Current Android Toolchain & Built-In PP-OCRv6 Standard OCR:

- **Android Toolchain & Libraries (`mobile/android`)**: Upgraded to Android Gradle Plugin 9.5.3 with built-in Kotlin compilation (the separate `org.jetbrains.kotlin.android` plugin is gone), Kotlin 2.5, Gradle 9.6.1 in CI, and `compileSdk` 36 (`targetSdk` stays 35). Moved the ML Kit Document Scanner from `16.0.0-beta1` to stable `16.0.0`, and bumped AppCompat 1.8.0, Material 1.14.0, RecyclerView 1.4.0, CameraX 1.7.0 and Robolectric 4.18.1. Migrated `kotlinOptions` to `kotlin { compilerOptions }`. The release APK shrank from 74.5 MB to 73.8 MB; all 22 JVM/Robolectric unit tests pass.
- **Standard OCR Is Built-In PP-OCRv6 Small (`ocr/models.py`, `models_manager.py`, `settings.js`)**: Benchmarking showed RapidOCR >= 3.9 already bundles PP-OCRv6 Small as its default model, so Standard OCR runs it out of the box. The *PP-OCRv6 Small* model pack is now shown as *Built in* instead of downloading 31 MB of identical copies, and the *PP-OCRv6 Tiny* pack now states its trade-off: about 2.4x faster on Latin-script pages (15.3 s vs 37.4 s on the OCR score set, same accuracy) but much less accurate on Chinese and Japanese. Per-script readers (Russian, Arabic, Korean, Thai, Greek, Hindi, ...) keep their PP-OCRv5 models. Full numbers: `docs/superpowers/reports/2026-12-19-ocr-v6-standard-benchmark.md`.

## 3.1.5

Blank-Page Rendering Hotfix:

- **High-DPI Scan / Photo Rendering**: Set `maxImageSize: -1` in `pdfjs.js` so PDF.js never drops oversized embedded images (such as 600 DPI scanned pages or high-resolution phone photos) as blank pages, while keeping `canvasMaxAreaInBytes: 32 * 1024 * 1024` to safely downscale them via `ImageResizer` without excessive RAM usage.
- **Hidden/Minimized Reader Recovery**: Reset `ResizeObserver` cached dimensions when the reader is hidden, defer preset fit-scale calculations if `pagesinit` runs against a `0px` container, always trigger `pdfViewer.update()` on visibility/resize recovery and `reader.show()`, and guard `trimPdfViewerMemory()` against clearing pages when visible/current page IDs cannot be determined.

## 3.1.4

Native Vector & C++ PDFium Print Engine, High-DPI Lossless Browser Printing & Fit-to-Page Fixes:

- **Native Vector & C++ PDFium Desktop Print Engine (`printing.py`, `server/print_routes.py`, `gui.py`, `reader-save.js`, `reader.css`)**: Added localhost-only OS printer discovery and native vector printing (`/api/print/printers`, `/api/print/native`, excluded from LAN exposure). On Windows, prints directly via Win32 GDI + C++ PDFium `FPDF_RenderPage` (`FPDF_PRINTING`) with 32-bpp `StretchDIBits` fallback, hardware `GetDeviceCaps` printable margins, per-page `ResetDCW` orientation switching, and optional native `PrintDlgW` system dialog; on macOS and Linux, spools lossless vector PDFs via CUPS `lp` with copies, duplex, color/grayscale, fit/shrink/actual scaling, margins, and orientation. Upgraded the Print Options dialog with an OS Destination selector, Native Vector Engine badge, Copies/Two-sided/Color controls, and Browser Print Preview / Save as PDF fallback.
- **High-DPI Lossless Browser Printing & Fit-to-Page Fixes (`reader-save.js`, `reader.css`)**: Raised default print resolution from 150 DPI to 300 DPI (with 150/300/450/600 DPI presets and automatic lossless PNG encoding at `>= 300` DPI), raised canvas bounds (`10240 px` / `50 MP`), added a bounded image decode pixel budget (`DECODE_PIXEL_BUDGET`) and exact `Math.round` canvas sizing, replaced `100vw/100vh` with percentage page-box CSS layout (`width: 100%; height: 100%`), added Fit to page / Shrink oversized / Actual size (100%) sizing modes with Printer-safe (`6 mm`) / None / Standard (`12.7 mm`) margins, and added named `@page` rules for mixed portrait/landscape documents.
- **Android High-DPI & Lossless Partial-Range Printing (`DocumentEngine.kt`, `PdfPrintDocumentAdapter.kt`, `OfflinePdfActivity.kt`)**: Added lossless PDFBox vector subsetting (`copyPrintablePdfPagesTo`) for partial ranges, `renderPageForPrint` (`RENDER_MODE_FOR_PRINT`, 300–600 DPI up to `5100 px` / `26 MP` with OOM retry and `Paint.FILTER_BITMAP_FLAG`), 300 DPI default `PrintAttributes.Resolution`, and `minMargins`-aware fit-to-page layout (`computeFitToPageLayout`).

## 3.1.3

WebView2/PDF.js GPU Memory Reduction & Resilient Update Fetching:

- **WebView2 & Reader Memory Reduction**: Disabled PDF.js OOP-R HWA canvases (`enableHWA: false`) and detail canvases (`enableDetailCanvas: false`), bounded canvas/image pixel budgets (`maxImageSize`, `canvasMaxAreaInBytes`, `maxCanvasPixels`), wired `renderingQueue.onIdle` (`doc.cleanup()`), debounced `pagerendered`, and `visibilitychange` memory trimming in `pdfjs.js`, `reader-render.js`, and `splitview.js`, reduced `THUMBS_KEPT` (`150` -> `36`) and cleared closed sidebar thumbnails in `reader-nav.js`, fixed splitview `openDocument` / `destroyTask` resource leaks, capped `turborender` whole-sheet blueprints (`<= 4096px`, `<= 12 MP`) while preserving zoomed tile DPI, capped Turbo caches (`24` -> `10`) and revoked evicted active `blob:` URLs, zeroed temporary canvases / called `page.cleanup()` across overlay/editor modules, and added Windows WebView2 GPU flags and `MemoryUsageTargetLevel` hooks in `gui.py`.
- **Resilient Cross-Platform & Android Update Fetching**: Added `certifi` and `truststore` dependencies and PyInstaller collection (`pyproject.toml`, `requirements.txt`, `packaging/build_app.py`), OS trust-store / CA bundle / relaxed strict-X509 TLS fallback and WinHTTP PAC/WPAD proxy resolution in `update.py`, zero-API-quota `github.com/releases` HTML fallback and ETag `304 Not Modified` reuse across Desktop (`update.py`) and Android (`UpdateChecker.kt`), `browser_download_url` asset preference, frozen OS-specific standalone asset selection, 5-minute failed-check TTL with clock-jump protection, 256 KB chunked downloads with retry, `--use-feature=truststore` pip fallback, Settings UI error/button hardening (`settings.js`), and scrubbed update diagnostics (`applog.py`).

## 3.1.2

Security Hardening, Ed25519 Signed Releases, Architecture, Reliability & Engineering Governance:

- **Release Signing & Security Hardening**: Embedded the production Ed25519 public key (`pdfmanager/relsign.py` and Android `UpdateChecker.kt`) and enforced cryptographic signature verification across every Desktop and Android update path (`pdfmanager/update.py`, `packaging/release.py`, `.github/workflows/release.yml`, `.github/workflows/build-app.yml`); verified updater backup rollback and failed-install recovery; documented offline LTV `/DSS` certificate revocation behavior (`pdfmanager/certsign.py`); and fixed adversarial security & fuzz findings across PDF parsing, file conversion, e-books, and LAN endpoints.
- **Architecture & Engine Boundaries**: Established a structured error hierarchy (`pdfmanager/errors.py`) and unified resource-managed engine and atomic-I/O boundary (`pdfmanager/engines.py`); separated pure CLI argument parsing (`parse_args`) from command execution (`dispatch_command`); and modularized oversized CLI, server route, and file-operation dispatch handlers (`FILE_OP_HANDLERS`, declarative GUI route tables).
- **Reliability, Memory & Build Verification**: Added unseen PDF structure regression coverage (`ObjStm`/xref streams, `/Prev` chains, inherited `/Pages`, array `/Contents`, `/UserUnit`, PDF 2.0 OCGs), expanded malformed-file and deterministic byte-mutation fuzz testing, added bounded-memory (`RLIMIT_AS`) stress tests for 600-page, high-resolution, and 128 MB HTTP-range streaming documents, and added cross-platform build integrity verification (`tests/e2e/verify_app_build.py`) across Windows, macOS, Linux, and Android.
- **Long-Term Engineering Governance**: Enforced Ruff linting, Mypy static type checking (`pyproject.toml`), and static JS syntax verification in CI (`tests.yml`), published `docs/API.md`, `docs/DEPENDENCY_POLICY.md`, and `docs/SCREEN_READER_TESTING.md`, exported structured `pip-audit.json` vulnerability reports in `audit.yml`, added live Playwright Chromium CDP Accessibility Tree tests (`tests/test_screen_reader_a11y.py`), and added automated performance regression gates (`packaging/perf_thresholds.json`, `packaging/benchmark.py`).

## 3.1.1

File Conversion Security Hardening, Fidelity, Performance & Parity Polish:

- **Conversion Security & Atomic Reliability**: Replaced prefix XML scanning with full Expat DTD/ENTITY rejection in `universal.py`, hardened `office.py` HTML-to-PDF SSRF checks (blocking private/reserved/multicast ranges and failing closed on DNS errors) and CSP/`<base>` injection for both Chrome and LibreOffice, blocked `javascript:`/`data:`/`vbscript:` XSS URIs in `webpage.py` and `markdown_export.py`, closed spoofed zip-bomb and symlink bypasses in `cbz.py`, and made conversion outputs write atomically across `webpage.py`, `office.py`, `cbz.py`, `core/convert.py`, `tables.py`, `markdown_export.py`, and `filetools.py`.
- **Image, Document & Layout Fidelity**: Fixed unitless TIFF `(1, 1)` DPI blowup and clamped unconstrained PDF pages to PDF 1.7's 14,400 pt limit (`core/convert.py`, `cbz.py`), fixed Pillow 13 JPEG passthrough and 16-bit grayscale scaling (`pageimages.py`, `cbz.py`, `imaging.py`), preserved ICC/Cal color spaces and `q`/`Q` graphics-state stacks during color conversion (`imaging.py`), added proper RTF destination decoding, XLSX `inlineStr` + natural sheet ordering, and `.eml` HTML fallback (`universal.py`), stripped invalid XML control characters in PPTX export (`slides.py`), and preserved whitespace in Markdown code spans (`markdown_export.py`).
- **Performance & Memory**: Reduced layout box-merging ($O(N^3) \to O(N \log N)$) and prefix artefact checks ($O(N^2) \to O(N)$) in `webpage.py`, optimized borderless table column detection to an $O(S \log S)$ sweep-line and subset-OCR'd only requested pages in `tables.py`, parallelized `pdf_to_images()` encoding in `core/convert.py`, added singleflight deduplication and native `.pdf` fast-path to `universal.to_pdf_bytes_cached()`, and kept comic/image batch payloads lazy (`cbz.py`).
- **Server, CLI & UI Parity**: Fixed `receipts` file mode, single-page image MIME responses, `to-md` asset zipping, and exposed `engine` (`pdfa`), `webp`/`tiff` (`to-images`), `pages` (`text`, `pdf-to-epub`), `quality` (`pdf-to-cbz`), and ANSI/Arch sizes (`from-drawing`); aligned CLI flags and per-file passwords (`cbz-to-pdf`, `pdf-to-cbz`, `pdf-to-epub`, `to-excel`, `translate`); fixed reader translate pack mapping (`madlad-400-3b`), image extension detection, drop hints, and missing tool taglines in `app-core.js` and `tools.js`.

## 3.1.0

E-Book Studio, Reflowable Reading View, Bookshelf 3.0 & Measurement / Vector / CAD Polish:

- **Unified Offline E-Book Engine**: Consolidated EPUB, FB2 / `.fb2.zip`, and DRM-free MOBI / AZW3 support across `ebooks.py`, `epub.py`, and `universal.py`, with page-size presets in `ebook_to_pdf` and bidirectional PDF -> EPUB 3.3 export (`pdf-to-epub`).
- **Reflowable Reading View (`Aa`) & Bookshelf 3.0**: Added a reflowable reader mode with typography controls alongside Bookshelf 3.0 metadata/spine handling and OPF spine-order FTS5 full-text indexing.
- **Read-Aloud TTS & Sleep Timer**: Fixed TTS voice selection, added a Sleep Timer, and enabled direct text extraction from e-book formats without intermediate conversion overhead.
- **Tools, CLI & Android E-Book Support**: Added `pdf-to-epub`, `epub-to-pdf`, and `ebook-info` CLI/UI tools, plus an upgraded Android EPUB reader and XXE-hardened FB2 reader.
- **Measurement, Vector, Markup & CAD Polish**: Refined dense CAD intersection snapping and snap filters (`snap.js`), circular Bézier center/quadrant snaps and tessellation suppression (`measure.js`, `measuring.js`), concave `labelPoint`/slope/circle/multi-viewport scale handling, dashed/dotted strokes and `fill_opacity` markup roundtrip (`markup.py`), circle/count/volume/cost takeoff exports (`quantities.py`), and Arch/ANSI papers plus architectural/engineering scales in DXF export (`dxf.py`).

## 3.0.0

Major Architecture, UI/UX, Performance & Quality Milestone Across Desktop, Android, CLI & CI:

- **Android Native Printing, Hardening & Modularization (`mobile/android`):**
  - Added native Android `PrintManager` integration via `PdfPrintDocumentAdapter.kt` and crisp vector toolbar icon `ic_zpdf_print.xml` so PDFs print directly from the offline reader without external apps.
  - Hardened PDFium/Bitmap/FileDescriptor lifecycles, bitmap reuse, and scanner/reader thread safety.
  - Modularized `OfflinePdfActivity.kt` and `MainActivity.kt` into 8 focused Kotlin components (`AppSettingsSheet.kt`, `DesktopHubSheet.kt`, `OfflineToolsSheet.kt`, `ReaderAdapters.kt`, `ReaderSheets.kt`, `ReaderTtsController.kt`, `OfflinePdfActivity.kt`, `MainActivity.kt`).
  - Added 6 JVM & Robolectric unit test suites (`CompanionSyncTest.kt`, `DocumentEngineAndToolsTest.kt`, `DocumentScannerEngineTest.kt`, `PairedComputersStoreTest.kt`, `RecentDocsStoreTest.kt`, `UpdateCheckerTest.kt`) wired into GitHub Actions (`android-unit-tests`).
- **Desktop UI/UX Polish (`pdfmanager/static/app.css`, `reader.css`, `reader.js`, `gui.py`):**
  - Unified CSS design tokens, high-contrast `:focus-visible` outlines, tablet responsive rules (`@media (min-width: 761px) and (max-width: 980px)`), and updated startup backdrop (`#e9ebee` light / `#0f1114` dark).
  - Organized the Reader overflow menu into scannable categories (*View & Themes*, *Document & Save*, *Review, Forms & OCR*, *AI, Translate & Export*).
- **Desktop JS & Python Monolith Refactoring:**
  - Split `pdfmanager/static/reader.js` (2,941 → 1,372 lines) into focused ES modules (`reader-preflight.js`, `reader-tools.js`, `reader-tts.js`, `reader-turbo.js`) and extracted `pdfmanager/static/bookshelf-ui.js`.
  - Split `pdfmanager/server/reader_routes.py` (2,040 → 820 lines) into cohesive mixins (`library_routes.py`, `companion_routes.py`, `turbo_routes.py`, `ai_study_routes.py`) and added `mtime_ns`-cached `_load_gui_html()`.
- **Real-World Performance, Memory & CLI Ergonomics:**
  - Accelerated Bookshelf scanning (`os.scandir`, `total_items`, `mtime_ns`, explicit bitmap close) and full-text library indexing (`PRAGMA journal_mode=WAL`, `pages_map` cleanup, 16-page `pypdfium2` batch extraction outside the DB lock).
  - Added concurrency-4 `IntersectionObserver` lazy thumbnail loading with a 120-entry LRU object-URL cache in `bookshelf-ui.js`, bounded undo/redo buffers (`UNDO_MAX_BYTES`) with full tab-close buffer release in `tabstate.js`, `Uint32Array` `sameBytes()` comparison in `tabs.js`, thumbnail canvas GPU release & `requestAnimationFrame` scroll throttling, lazy idle trimming (`turborender.py`), bounded LRU Turbo book cache (`turbo_routes.py`), lock-free OCR text-layer pre-checks (`ocr/runner.py`), RFC 9110 `q=0`-compliant `_accepts_gzip()` negotiation, and the `zpdf` CLI entrypoint alongside `pdfm` in `pyproject.toml`.
- **Playwright Chromium Browser E2E CI & Updated Benchmarks:**
  - Added automated headless Chromium browser E2E tests (`tests/test_e2e_v300_browser.py`) wired into `.github/workflows/tests.yml` (`browser-e2e`), plus `library_index` and `turbo_render` workloads in `packaging/benchmark.py` and the `tests/test_v300_milestone.py` regression suite.

## 2.9.7

Deep Full-Stack Bug Sweep (31 Confirmed Bugs Fixed Across Web Frontend, Python Backend & Android):

- **Web Frontend (6 fixes):**
  - Fixed OCR Find & Replace (`checkocr.js`) crashing `_changeDocument` by returning the raw `Response` from `make()` and reloading inside `after:`.
  - Fixed Turbo Zoom In (`reader.js`) shrinking the page by normalizing `t.zoom` as a multiplier of `baseScale`.
  - Added `.gif` support to `openImageFiles` (`tabs.js`), cleared stale uploaded signature state on canvas draw/clear (`sign.js`), forwarded active PDF passwords to `/api/text/rescue-ocr` (`textedit-ui.js`), and moved Crop/Attachments/Preflight success toasts into `_changeDocument`'s `after:` callback so errors/cancellations aren't masked.
- **Python Backend & Server (13 fixes):**
  - Fixed broken `assistant._chat()` call signatures in `receipts.py` and `study.py`, and fixed 0-based vs. 1-based page range indexing in `study.generate_flashcards()`.
  - Fixed Windows file-handle leaks (`WinError 32`) in warm OCR worker pools (`ocr/runner.py`) by closing `pdfium.PdfDocument` in `try/finally`.
  - Fixed infinite-loop / OOM DoS on malformed FDF delimiters (`forms/data.py`), 0-page crashes in `preflight.py` (`compute_ink_grid`, `render_plate_preview`), LAN SSRF/host-process exposure in `tool_routes.py` (`web`, `sign-cert`, `from-office`, `from-drawing`), and missing MIME types (`.tsv`, `.md`, `.xml`, `.wav`, `.cbz`, `.zip`) in `operations/runner.py`.
  - Hardened thread safety and resource cleanup across `scanner.py`, `sessions.py`, `update.py`, `sane.py`, `tray.py`, and `gui.py`.
- **Android App (12 fixes):**
  - Fixed pinch-zoom re-render zoom reset (`OfflinePdfActivity.kt`), vertical-mode override during annotation, and pinch-to-zoom pointer jump on `ACTION_POINTER_UP`.
  - Fixed `PdfRenderer.Page` leaks on OOM (`MobilePdfTools.kt`, `OfflineOcrEngine.kt`), stencil/alpha-mask corruption and file-bloat regressions in `compressPdf()`, temp cache file leaks on open failures (`DocumentEngine.kt`, `MobilePdfTools.kt`), and `RecentDocsStore.clearAll()` deleting unrelated app caches.
  - Hardened `CompanionSync.kt` (atomic `.part` downloads, duplicate-title progress collision, favorite sync), `PairedComputersStore.kt` (legacy URL validation + `@Synchronized`), `UpdateChecker.kt` (HTTP disconnect on error), `DocumentScannerEngine.kt` (in-place pixel transform saving ~20 MB per pass + bitmap recycling), and `MainActivity.kt` (3-thread background pool).

## 2.9.6

High-Speed, Low-Memory Print Engine Optimization (`reader-save.js`, `reader.css`):

- **10×–15× Faster Page Encoding & ~10× Less RAM:** Switched print rasterization from slow main-thread PNG encoding to **`OffscreenCanvas.convertToBlob({ type: "image/jpeg", quality: 0.92 })`** (off-main-thread when supported) on a **single reused opaque canvas** (`{ alpha: false }`, white pre-fill), cutting per-page encoding from ~500 ms to ~25 ms and slashing blob memory ~10×.
- **Pipelined Prefetch, Overlapping Decode & Single-Reflow Append:** Prefetches the next PDF page (`doc.getPage(pageNums[i + 1])`) while the current page renders/encodes, overlaps `img.decode()` with subsequent page renders, and appends all pages in one `DocumentFragment`.
- **Cancellable Progress Bar & Mixed-Orientation Auto-Detection:** Added a floating `.rd-print-progress` bar with live progress and instant **Cancel** / `Escape` abort (`activeRenderTask.cancel()`), automatic mixed portrait/landscape `@page { size: auto }` detection, and persistent `pdfm-print-dpi` / `pdfm-print-orient` preferences.

## 2.9.5

1-Click Print Toolbar Button, Print Options Dialog & Print Engine Bug Fixes (`reader.js`, `reader-save.js`, `reader-render.js`, `reader.css`):

- **1-Click Print in the Reader Toolbar:** Added a dedicated **Print (`Ctrl+P`)** button directly in the main Reader toolbar beside Find and Annotate (no longer buried inside the overflow `…` menu) and added `Ctrl+P print` to the empty-state shortcut hints.
- **Interactive Print Options Dialog:** Opening Print now lets you choose **Pages** (*All pages*, *Current page*, or *Custom range* with live validation), **Orientation** (*Auto*, *Portrait*, *Landscape*), **Quality** (*150 DPI* or *300 DPI*), and **Include annotations & filled form fields**.
- **Fixed Premature 1-Second Teardown Bug:** Replaced the broken `setTimeout(..., 1000)` cleanup (which deleted `#rd-print` and revoked `blob:` URLs while the print dialog was still open on WebView2/Chromium/macOS, producing blank pages or printing app chrome) with `afterprint` + `matchMedia("print")` teardown.
- **Fixed Re-Entrancy, Giant-Sheet `toBlob` Null Crash & View Rotation:** Added a `this._printing` re-entrancy guard, clamped print canvas dimensions (`4096` px / `12M` px) with JPEG fallback + immediate GPU canvas release + `page.cleanup()`, applied `this.pdfViewer.pagesRotation` to printed orientation and viewports, and forced a clean white light-mode sheet in `@media print` even when Smart Night or Dark Mode is active.

## 2.9.4

Second-Pass Full-Codebase Bug Sweep across Python Backend, Web Frontend, and Android App (24 confirmed bugs fixed):

- **Python Backend:**
  - Replaced nonexistent `core.parse_pages()` with `pageranges.parse_page_ranges()` in `assistant.py`, `crop.py`, `server/operations/dispatch.py`, and `cli/commands_convert.py`, and converted to 1-indexed page numbers for `dxf.pdf_to_dxf()`.
  - Fixed `manga-batch` in `dispatch.py` to return `[Path(p) for p in res["outputs"]]` instead of falling through to a nonexistent `*_manga-batch.pdf`.
  - Replaced `bool(opts.get(...))` with `_bool(opts.get(...))` for multipart string options in `to-md`, `study`, and `kb-bundle` (`dispatch.py`).
  - Acquired `core.PDFIUM_LOCK` around `pypdfium2` calls in `sheetsets.link_sheets()`.
  - Fixed `filing.extract_fields()` calling nonexistent `ocr.ocr_pdf()` → `ocr.run()`.
  - Passed `dst_lang` argument to `tr_layout._shape_rtl()` in `epub.epub_to_pdf()`.
  - Fixed `ThreadPoolExecutor`/`ProcessPoolExecutor` leak on non-`Cancelled` exceptions in `core/io.py` `batch_run()`.
  - Made `bookshelf.py` JSON writes atomic (`os.replace`) and locked `_load_meta()` in `scan_library()` and folder mutations.
  - Moved `doc.init_forms()` inside `try/finally` in `compare.py` so native PDFium handles are never leaked on error.
- **Web Frontend:**
  - Imported `pdfjs` in `reader-nav.js` (fixed blank sidebar page thumbnails) and exported/imported `ZOOM_PRESETS` via `readerkit.js` (fixed `ReferenceError` on every `scalechanging` zoom event).
  - Replaced nonexistent `tab.doc` with `this.doc` / `r.doc` in `reader.js`, `manga-lens.js`, and `splitview.js` (restoring Translate Page, Manga Lens, and Live Translation Split View).
  - Renamed duplicate `TabState` getter `get closed()` → `get isClosed()` in `tabstate.js`.
  - Added `this.isPristine()` checks before sending on-disk `fileId` in `vlmOcrCurrentPage`, `_startReadAloud`, `redlineWithFile`, `exportStudyPack`, and `exportKnowledgeBundle` (`reader.js`).
  - Decoded percent-encoded `X-Pdfm-Filename` headers in `mobile-drop.html`.
- **Android Kotlin App:**
  - Fixed `RejectedExecutionException` crash when closing `OfflinePdfActivity` mid-save, guarded `openDocumentUri()`/`renderSinglePage()`/adapter/tool/sync `runOnUiThread` callbacks with `isFinishing || isDestroyed`, and added monotonic `searchGen` in `showSearchSheet()`.
  - Fixed `OfflinePdfActivity.goToPage()` to re-render `singlePageView` when navigating pages during Annotate mode from Vertical Scroll.
  - Fixed `CameraScannerActivity` review state corruption after cancelling the SAF Save picker (no duplicate pages on "+ Scan Next", no stale edits on re-save, no phantom page on Retake).
  - Added password decryption support and 0-page guards to `MobilePdfTools.exportPageAsImage()` and `parsePageSpec()`, and passed `currentPassword` from `exportPagePngLauncher`.
  - Fixed Read Aloud (`TextToSpeech`) init-failure recovery and Stop-during-init cancellation in `OfflinePdfActivity.kt`, and hardened `CompanionSync.pullDesktopFile()` against dot-only filenames.

## 2.9.3

Full-Codebase Bug Sweep across Python Backend, Web Frontend, Packaging, and Android App:

- **Web Frontend & Packaging:**
  - Fixed `this._bytes()` → `this._currentBytes()` in `pdfmanager/static/reader.js` so Save / Save As / export actions no longer throw `TypeError`.
  - Replaced all 15 undefined `toast()` calls with `appToast()` in `pdfmanager/static/settings.js` and `pdfmanager/static/tools.js`, and filtered `null` `citeBar` nodes in `shelfAskBox.replaceChildren(...)`.
  - Added `"static/*.html"`, `"static/*.svg"`, and `"static/*.webmanifest"` to `pyproject.toml` `[tool.setuptools.package-data]` so wheel/pip installs include all static assets.
  - Added missing `windows` namespace declaration and qualified `windows:SUPPORTED_Windows10` in `packaging/windows/policy/ZPDF.admx`.
- **Python Backend:**
  - Fixed `NameError` in `pdfmanager/redact.py` (missing `import logging`) and `pdfmanager/certsign.py` (`timezone.utc` → `dt.timezone.utc`).
  - Serialized `pypdfium2` calls with `core.PDFIUM_LOCK` in `pdfmanager/universal.py` and `pdfmanager/turborender.py`, and translated low-level render/search errors to `UserError` in `pdfmanager/server/reader_routes.py`.
  - Added `_COMPANION_SYNC_LOCK` + atomic `appdata.write_private()` writes for `companion_sync.json` in `reader_routes.py`.
  - Made `pdfmanager/fonts.py` thread-safe with `_loaded_lock` + monotonic `_font_seq` and hardened `_hex_codes()` / `parse_to_unicode()` against odd-length hex and `bfrange` overflow.
  - Made `ezdxf` lazy-imported in `pdfmanager/dxf.py` and ensured `pikepdf.new()` is closed via `try/finally`.
  - Cleaned up `ocr_tmp_dir` on `progress.Cancelled` in `pdfmanager/translate/pipeline.py`.
- **Android Kotlin App:**
  - Fixed `/Rotate` page coordinate and text-matrix mapping in `MobilePdfTools.burnInkAnnotations()`, added EXIF orientation handling to `decodeDownsampled()`, and guarded bitmap scaling/recycling in `MobilePdfTools.kt`, `OfflineOcrEngine.kt`, and `DocumentScannerEngine.kt`.
  - Added `@Volatile closed` guards and `4096` px height caps in `DocumentEngine.kt`, clamped Unicode `lowercase()` snippet/span bounds in `DocumentEngine.kt` & `OfflinePdfActivity.kt`, and moved `pageCount`/`pageIndex` UI updates onto the UI thread with `isFinishing || isDestroyed` guards.
  - Fixed CameraX / ML Kit lifecycle races in `QrPairScannerActivity.kt` and `CameraScannerActivity.kt` (`@Volatile` cross-thread fields, `isFinishing || isDestroyed` guards, safe `barcodeScanner.close()` on `analyzerExecutor`).
  - Hardened update integrity & LAN pairing in `MainActivity.kt` and `PairedComputersStore.kt`: failed SHA-256 verification (`SecurityException`) no longer falls back to opening the browser, and non-private-LAN URLs are rejected in both `promptServerUrl()` and `PairedComputersStore.upsert()`.

## 2.9.2

Hybrid Bright-Paper Primary + Ink-Masked White-on-White Scanner Fix (`DocumentScannerEngine.kt`):

- **Restored Rock-Solid Bright-Paper Primary Path (`borderMedian` + `centerP75`).** Fixed a `v2.9.1` regression where raw Hough line-voting ran ahead of bright-paper segmentation and allowed horizontal lines of printed text inside the document to outvote the outer paper border. Distinct-contrast scenes (`centerP75 - borderMedian >= 18`) now use bright-paper connected-component segmentation first (immune to internal text, `<1%` corner error).
- **Dark-Ink Masking for White-on-White Scenes.** On low-contrast white-paper-on-white-desk scenes (`centerP75 - borderMedian < 18`), dark printed ink (`raw < centerP75 - 38`, dilated by 2 px) is now masked out before Sobel + Oriented Hough so printed paragraphs vanish completely and only the 4 faint paper-border shadows vote (`<2%` corner error).

## 2.9.1

High-Accuracy White-on-White Offline Scanner Upgrade (`DocumentScannerEngine.kt`, `CameraScannerActivity.kt`):

- **Oriented-Edge NMS + Oriented Hough 4-Line Intersection.** Replaced the single-threshold extreme-pixel (`x+y`/`x-y`) corner heuristic with a zero-allocation `120×160` two-pass Gaussian pre-blur, Non-Maximum Suppression (NMS) along each pixel's gradient normal, and an Oriented Hough Transform that computes exact mathematical intersections of the 4 strongest straight document borders.
- **White-Paper-on-White-Desk Sensitivity.** Capped the adaptive edge threshold at `40` (82nd percentile) and tightly capped per-pixel Hough vote weights so heavy black printed text inside the page never drowns out faint gray drop-shadow borders on white or light-wood desks.
- **Multi-Signal Perimeter Scoring & Sub-Pixel PCA Line Refinement.** Scores candidate quads by continuous edge-normal support across all 4 sides + interior/exterior contrast + rectangular angle sanity (`52°–128°`), then refines each winning border with weighted PCA least-squares over NMS edge inliers for sub-pixel corner lock.
- **Pixel-Exact 4:3 FOV Alignment.** Aligned CameraX `Preview`, `ImageCapture`, and `ImageAnalysis` to `AspectRatioStrategy.RATIO_4_3_FALLBACK_AUTO_STRATEGY` so the live overlay aligns pixel-for-pixel with the viewfinder on tall 19.5:9 / 20:9 displays.
- **Fixed Built-In Scanner & Image-to-PDF Save Error (`MobilePdfTools.kt`).** Fixed a Kotlin Elvis-operator bug in `decodeDownsampled()` where `?.use { BitmapFactory.decodeStream(..., inJustDecodeBounds=true) } ?: return null` unconditionally returned `null` (because Android's `inJustDecodeBounds` always returns `null`), causing *"Failed to save PDF: Could not decode any selected images"*.

## 2.9.0

60 FPS Silky Built-In Offline Android Document Scanner (`CameraScannerActivity.kt`, `DocumentScannerEngine.kt`):

- **60/120 FPS Display-Synced Interpolated Quad Overlay.** Replaced the 9 fps stepped corner overlay with a `postOnAnimation` framerate-independent exponential interpolation loop (`displayedQuad` → `targetQuad`, smooth progress bar, and smooth alpha fade-in/fade-out) that automatically idles when converged.
- **4-Frame Miss Hysteresis & Time-Based Auto-Snap.** Eliminated single-frame overlay flicker by holding the locked quad across up to 4 transient missed frames, and replaced frame-count snapping with a smooth **650 ms** steady-hold timer with tactile `CLOCK_TICK` haptic feedback on lock.
- **Zero-Allocation `640×480` Analysis at ~28 FPS.** Constrained CameraX `ImageAnalysis` to `640×480` via `ResolutionSelector`, sampled luma directly from `ByteBuffer.get(idx)` with reusable `ThreadLocal<GridScratch>` buffers (zero per-frame byte-array copies or GC pauses), and added a 3×3 integer Gaussian pre-blur + 1-pass morphological closing to lock cleanly onto low-contrast documents and shadowed edges.
- **Instant Shutter Feedback & In-Memory Capture.** Added tactile shutter haptics (`CONFIRM`), live viewfinder frame freeze (`captureFreezeView`), crisp 180 ms white shutter flash, and zero-disk-I/O in-memory JPEG capture via `ImageCapture.OnImageCapturedCallback`.
- **Zero-Freeze Async Review & Convex Corner Drag.** Moved review preview scaling, 90° rotation, and scan-filter previews onto `workerExecutor` with generation-token cancellation (`filterRequestGen`) so review entry and filter switching never block the UI thread, and enforced strict polygon convexity (`DocumentQuad.isPolygonConvex`) during manual corner dragging.

## 2.8.0

High-Fidelity Engine Upgrade (Text Editing, Rendering Sharpness, Conversions & OCR/Translation Layout):

- **In-Place PDF Text Editing & Reflow Fidelity (`textedit/rewrite.py`, `textedit/extract.py`, `fonts.py`).**
  - Fixed reflow visual verification masks on non-zero/negative `MediaBox`/`CropBox` origins by recording `crop_bottom` instead of hardcoding `0.0`.
  - Upgraded cover-up background sampling to symmetric luminance-trimmed pixel medoids so cover-ups never synthesize phantom RGB hues or bleed adjacent glyph/gridline pixels.
  - Extended PostScript italic suffix detection (`-BoldIt`, `-NarrowIt`, `-Ital`, `-Slanted`), added `semibold`/`demi` weight matching, and prioritized normal-width system fonts over Condensed/Narrow variants in `fonts.installed_font()`.
- **PDF & CAD Rendering Sharpness (`turborender.py`, Android `DocumentEngine.kt`, `OfflinePdfActivity.kt`).**
  - Fixed rotated zoom-tile cropping (`rot in (90, 270)` swapping `pw, ph`), enabled PDFium LCD subpixel text hinting (`optimize_mode="lcd"`), and switched zoomed tiles & ≥200 DPI renders to **lossless WebP** (`VP8L`) so 1 px CAD hairlines and crisp text stay completely free of 4:2:0 ringing.
  - Fixed Android tall-page aspect-ratio distortion at the 5400 px cap (`min(safeW / pw, 5400f / ph)`), preserved exact viewport pan offset when swapping in hi-DPI bitmaps (no snap-back to center), and lowered the hi-res zoom settle threshold from `1.75×` to `1.35×`.
- **Format Conversion Fidelity (`universal.py`, `dxf.py`, `epub.py`).**
  - Upgraded `universal._render_paragraphs_pdf()` to select Unicode-capable fonts via `fonts.font_for()` per block (preserving CJK, Cyrillic, Greek, Arabic, and math/CAD symbols) and wrap wide code/table lines instead of silently truncating at 110 characters.
  - Upgraded `dxf.py` to expand AutoCAD control codes (`%%c` → `Ø`, `%%p` → `±`, `%%d` → `°`, `\U+XXXX`), tessellate curved `LWPOLYLINE` bulge arcs via `flattening()`, and increase circle/arc/ellipse/spline smoothness.
  - Added RTL BiDi/Arabic shaping (`_shape_rtl`) and right-alignment (`TA_RIGHT`) for RTL EPUBs in `epub.py`.
- **OCR Text-Layer Alignment & Manga/Book Translation Layout (`textlayer.py`, `translate/manga_ai.py`, `translate/manga.py`, `translate/layout.py`).**
  - Fixed OCR invisible text-layer pixel-to-point drift by computing exact `(sx, sy) = (display_w / img_w, display_h / img_h)` from `image_size` in both `add_text_layer()` and `record_unsure_words()`.
  - Added softly feathered Gaussian alpha masks to LaMa neural inpainting crops (`mask="auto"` compositing) to eliminate hard rectangular seams on screentones, and matched oval bubble font-fitting width to each line's elliptical chord (`2 * rx`) for uniform, larger comic lettering.
  - Replaced biased darkest-25% background trimming in `translate/layout.py` with symmetric 15% IQR pixel medoids so dark headers/banners stay dark, and lowered the auto-fit floor (`0.45×`) to prevent silent line clipping on expanded translations.

## 2.7.0

Real-World Document Depth, AI/OCR Glue Hardening & Engine Health Diagnostics:

- **Messy Real-World Document Edge Cases (`cbz.py`, `universal.py`, `fast_search.py`, `forms/`, `dxf.py`, `redact.py`, `textedit/rewrite.py`).**
  - Fixed guaranteed `NameError` (`MAX_PAGES`/`MAX_TOTAL_BYTES` → `MAX_CBZ_ENTRIES`/`MAX_CBZ_UNCOMPRESSED_BYTES`) on real RAR `.cbr` archives and replaced spoofable ZIP header checks with streaming byte-capped readers in `cbz.py` and Office pure-Python fallback (`universal.py`, capping entry count & decompressed bytes).
  - Keyed `fast_search._DOC_CACHE` by password digest (preventing encrypted PDF cache bypass), handled empty/wrong passwords cleanly in the `pypdf` fallback, and wrapped `pypdf` decrypt/parse errors into `PdfManagerError`.
  - Fixed checkbox/radio `/AP /N` `StreamObject` corruption in `forms/data.py` and `forms/_base.py` (never writes `/V /Type`), and hardened `forms/fields.py` against `NullObject` in `/AcroForm`, `/MarkInfo`, `/Ff`, `/Q`, `/MaxLen`, `/MK`, and `/BS`.
  - Fixed `DXFTableEntryError` on entities referencing undefined layers (`dxf.py`), rejected `scale="1:0"` (`ratio <= 0`), handled 0-page PDFs cleanly in `redact.find_text()`, and projected `textedit.verify_visual_fidelity()` masks through `FPDF_PageToDevice` so rotated pages and non-zero `MediaBox`/`CropBox` origins verify accurately.
- **AI, OCR, TTS & Translation Glue Isolation (`models_manager.py`, `turborender.py`, `tts.py`, `manga_ai.py`, `ocr/runner.py`, `i18n.py`, `translate/models.py`, `translate/engines.py`, `assistant.py`, `vlm.py`, `reader_routes.py`).**
  - Fixed guaranteed `AttributeError` downloading Kokoro TTS (`manga_ai._download_file` → atomic `i18n._http_download_to_file`) and fixed `ppocr_v6` / `best_*.onnx` fallback filename detection and cleanup in `models_manager.py`.
  - Fixed Text Rescue OCR (`turborender.ocr_region()`) to delegate to ZPDF's real RapidOCR v3 engine + Tesseract CLI fallback instead of non-existent `rapidocr_onnxruntime`/`pytesseract` imports.
  - Fixed TTS backend selection (removed unimplemented `piper` from `preferred`), added automatic Kokoro → OS-native fallback in `auto` mode, wrapped OS subprocess failures into `PdfManagerError`, and added `--` before spoken text to prevent CLI flag parsing.
  - Added CUDA → CPU ONNX Runtime fallback + JSON validation in `manga_ai.py`, offline `best` → `standard` OCR fallback in `ocr/runner.py`, strict `Content-Length` truncation rejection in `i18n._http_download_to_file()`, CTranslate2/SentencePiece error wrapping in `translate/models.py`, `json.JSONDecoder().raw_decode()` in LLM translation & structured extraction, `self._json()` validation in TTS/library routes, and `pypdfium2` import guarding in `vlm.py`.
- **Offline Engine Health Diagnostics & Torture Tests (`pdfmanager/doctor.py`, `GET /api/health`, `tests/test_resilience_and_glue.py`).**
  - Added zero-network `doctor.health_report()` (exposed at loopback-only `GET /api/health`) and `tests/test_resilience_and_glue.py` covering real-world torture documents and optional-engine isolation.

## 2.6.0

Adversarial Security Hardening Release (LAN Server, Local WebViews & QR Pairing, Installers & Auto-Updaters):

- **LAN UDP Server & Companion HTTP Hardening (`gui.py`, `common.py`, `lan_beacon.py`, `bookshelf.py`, `reader_routes.py`).**
  - Enforced loopback-only privilege separation on Desktop admin routes (`/api/settings`, `/api/library/folder`, `/api/watch/*`, `/api/folder`, `/api/save/*`, `/api/update/*`, `/api/shellmenu`, `/api/quit`, `/api/instance`) so non-loopback LAN peers can only access Companion/Reader routes.
  - Hardened `_is_lan_host()` to enforce exact bound-port matching and reject multicast/malformed hosts, and removed raw `Host` header reflection from `/api/companion/info` and `/api/companion/qr`.
  - Hardened `LanDiscoveryBeacon` with private-LAN source IP filtering, per-IP (3/sec) and global (20/sec) rate limiting, and Windows `WSAECONNRESET` (10054) resilience.
  - Blocked Bookshelf symlinks escaping configured library folders, capped multipart form parts (`MAX_MULTIPART_PARTS = 250`), and switched Companion Bookshelf downloads to 64 KB streaming.
- **Local WebView (`pywebview` & Android `WebView`) & QR Pairing Hardening (`common.py`, `reader-render.js`, `PairedComputersStore.kt`, `MainActivity.kt`, `CompanionSync.kt`, `file_paths.xml`).**
  - Added strict `Content-Security-Policy` (`frame-ancestors 'none'`) and `X-Frame-Options: DENY` to `/mobile-drop` and `/`, and routed PDF push-button external URLs through `_openLink` confirmation.
  - Enforced private-LAN-only host validation in `PairedComputersStore.parsePairingPayload()` and `probeAndConnect()`, added an explicit confirmation dialog on `zpdf://pair` deep links, disabled `allowContentAccess`, pinned WebView navigation and `deliverPdfIntentToWebView()` to the active paired PC origin, restricted external intents to `http`/`https`, used only UDP packet source IPs in `CompanionSync.discoverDesktops()`, and scoped `FileProvider` to explicit subdirectories.
- **Installers, Auto-Updaters & Security Documentation (`update.py`, `UpdateChecker.kt`, `Install ZPDF.cmd`, `install.ps1`, `SECURITY.md`, `tests/test_security_audit.py`).**
  - Enforced `https://` + strict GitHub host allowlist on all initial requests and redirects in both Desktop (`update.py`) and Android (`UpdateChecker.kt`) updaters, and added cryptographic SHA-256 verification of downloaded Android APKs against their `.sha256` release assets before installer handoff.
  - Hardened Windows `Install ZPDF.cmd` to invoke PowerShell by absolute system path (`%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe`) and updated `install.ps1` to download Python into a per-run random temp subdirectory.
  - Added [`SECURITY.md`](SECURITY.md) threat model and [`tests/test_security_audit.py`](tests/test_security_audit.py) adversarial regression test suite.

## 2.5.1

Full-Codebase Bug-Squash & Reliability Hardening (20+ Desktop & Android Fixes):

- **Desktop Backend & Companion Fixes (`reader_routes.py`, `common.py`, `gui.py`, `fast_search.py`, `bookshelf.py`, `update.py`, `mobile-drop.html`).**
  - Fixed `NameError` (`_disposition` → `_download_headers`) in `GET /api/companion/library/download` so Android pulls Desktop Bookshelf books cleanly.
  - Fixed `NameError` (missing `io`/`re`/`zipfile` imports) in multi-chapter `_translate_manga_batch` and `_LOG` → `_log` in `gui.py` LAN beacon startup.
  - Added `.html` to `STATIC_TYPES` in `common.py` so `GET /mobile-drop` renders in mobile browsers instead of downloading as binary, and enabled `/api/events` whenever `lan_enabled=True` so beamed phone scans auto-open + toast in browser/app-window modes too.
  - Fixed two-way Bookshelf reading progress sync in both `GET` and `POST /api/companion/sync` to read nested `progress.updated_at`/`page`/`total` fields and blend Desktop progress before returning merged items.
  - Added `core.PDFIUM_LOCK` guards in `fast_search.py` and `bookshelf.py` convertible cover rendering, per-thread unique `.part` thumbnail filenames, `cache_key_path` for non-PDF fast search caching, downgrade protection in `update.download_standalone_release()`, and `X-Pdfm-Filename` support in `mobile-drop.html`.
- **Android Companion, Scanner, Reader & Lifecycle Fixes (`CompanionSync.kt`, `PairedComputersStore.kt`, `MainActivity.kt`, `OfflinePdfActivity.kt`, `CameraScannerActivity.kt`, `QrPairScannerActivity.kt`, `OfflineOcrEngine.kt`, `MobilePdfTools.kt`, `UpdateChecker.kt`).**
  - Fixed open-tab pull URL (`/api/open/<id>` → `/api/file/<id>`) and upgraded `sendFileToDesktop()` to 64 KB chunked UTF-8 streaming (prevents OOM on large PDFs and preserves non-ASCII filenames).
  - Fixed reader **Send to Desktop** to read active PC from `PairedComputersStore.getActive()`, preserved outer fragments on unencoded `zpdf://pair?url=...` URIs, and stopped removed legacy PCs from resurrecting.
  - Wrapped the reader annotation toolbar in a `HorizontalScrollView` so **Sign** and all 5 ink colors are reachable on portrait phones, and auto-reset reader rotation/auto-crop when entering annotate mode for accurate ink alignment.
  - Fixed `CameraScannerActivity` recycled-bitmap & duplicate-page races (`commitInFlight`, `currentPageCommitted`, immutable bitmap snapshot, `@Volatile` fields), `OfflinePdfActivity` TTS init destroy race, `QrPairScannerActivity` `ImageProxy` / ML Kit teardown races, `MainActivity` `WebView` destroy cleanup, `ParcelFileDescriptor` leaks in `OfflineOcrEngine` & `MobilePdfTools`, and `UpdateChecker` error-size logging.

## 2.5.0

ZPDF Android Native QR Code Pairing & Unlimited Multi-Computer Companion Support:

- **Native In-App QR Code Pairing Scanner (`QrPairScannerActivity.kt`, `build.gradle.kts`, `proguard-rules.pro`, `AndroidManifest.xml`, `gui.py`).**
  - Added a full-screen CameraX + on-device Google ML Kit Barcode/QR scanner (`com.google.mlkit:barcode-scanning:17.3.0`) launched right from **Desktop Companion Hub → Scan QR Code** (with flashlight toggle and glowing QR reticle).
  - Desktop `/api/companion/qr` and `/api/companion/info` now embed the computer's hostname (`&name=...`) so scanning the QR code in **ZPDF Desktop → Connect Phone** automatically names and pairs the computer in under a second.
- **Unlimited Multi-Computer Pairing & 1-Tap Switching (`PairedComputersStore.kt`, `MainActivity.kt`).**
  - Replaced single-PC pairing with a persistent multi-computer registry (`PairedComputersStore`) supporting **unlimited paired Desktop PCs** (Work PC, Home Desktop, MacBook, Linux Workstation) with automatic migration from previous single-PC setups.
  - Added a **Paired Computers** switcher inside the Desktop Companion Hub to switch the active PC in one tap, rename any computer, or remove individual PCs without affecting the rest.

## 2.4.0

ZPDF v2.4.0 Mega-Release — Desktop ↔ Android Live AirDrop Sync, Android On-Device ML Kit OCR & PDF Sticky Notes, Mobile Permanent Redaction / Watermark / PNG Export, and Desktop Standalone Auto-Updater + Instant Trigram Search:

- **Desktop ↔ Android Live Sync ("AirDrop for PDFs") (`reader_routes.py`, `gui.py`, `settings.js`, `CompanionSync.kt`, `MainActivity.kt`).**
  - **Auto-Beam Phone Scans to Desktop**: Enable **Auto-Beam Phone Scans to Desktop** in the Companion Hub — every scan taken on Android automatically beams over local Wi-Fi and pops open in a live ZPDF Desktop tab in `<1s` with a live toast notification.
  - **Desktop Bookshelf Library Pull**: Added `GET /api/companion/library` & `GET /api/companion/library/download` so Android can browse and pull *both* open Desktop tabs and your entire Desktop Bookshelf library onto your phone for 100% offline reading.
  - **Bidirectional Bookmarks & Progress Sync**: `/api/companion/sync` now merges per-document bookmarks (`zpdf_offline_bookmarks`) and writes synced phone reading progress directly into Desktop's Bookshelf Continue Reading store.
- **Android 100% On-Device OCR & Real PDF Sticky Notes (`OfflineOcrEngine.kt`, `MobilePdfTools.kt`, `InkOverlayView.kt`, `OfflinePdfActivity.kt`, `MainActivity.kt`).**
  - Integrated Google ML Kit Text Recognition (`com.google.mlkit:text-recognition:16.0.1`, bundled offline Latin model — works in Airplane Mode):
    - **Make Searchable (On-Device OCR)** in the Tools sheet converts any scanned/image-only PDF into a 100% searchable, selectable PDF by embedding an invisible aligned PDF text layer (`RenderingMode.NEITHER`).
    - **Automatic OCR Fallback in Reader**: Tapping **Copy Text / OCR Page Text** on a scanned page automatically runs on-device OCR so you can copy or share text from any scan with zero extra taps.
  - **Real PDF Sticky Notes (`PDAnnotationText`)**: Pin yellow sticky note comments anywhere on a page in the annotation toolbar, saved as standard PDF comment annotations compatible with Desktop ZPDF and Adobe Acrobat.
- **Android Mobile Redaction, Watermark & High-Res Export Studio (`MobilePdfTools.kt`, `InkOverlayView.kt`, `OfflinePdfActivity.kt`, `MainActivity.kt`).**
  - **Permanent Black-Box Redaction**: Drag opaque black redaction boxes over sensitive regions in the reader toolbar; saving permanently rasterizes and destroys the underlying text & pixels on redacted pages (not a removable overlay).
  - **Diagonal Text Watermark**: Stamp translucent 38° diagonal watermarks (`CONFIDENTIAL`, `DRAFT`, custom text) across all pages 100% offline.
  - **High-Res Page PNG Export**: Export any PDF page at crisp 2.5× resolution directly as PNG from the reader menu.
- **Desktop Verified Standalone Auto-Updater & Instant Trigram Full-Text Search (`update.py`, `fast_search.py`, `reader_routes.py`, `gui.py`, `settings.js`).**
  - **One-Click Verified Standalone Updates**: Added `update.download_standalone_release()` + `POST /api/update/download-standalone` so standalone Windows/macOS/Linux builds can download and cryptographically SHA-256 verify the latest OS installer right inside ZPDF's Update dialog.
  - **Instant Trigram Full-Text Search (`fast_search.py`, `POST /api/search/fast`)**: In-memory LRU-cached 3-gram inverted index resolves multi-term full-text PDF searches across hundreds of pages in milliseconds with contextual snippets.

## 2.3.0

ZPDF Android Seamless In-Place Updates — Permanent Release Signing, R8-Optimized Release APK & Native In-App APK Installer:

- **Permanent Android Release Signing & R8 Optimization (`build.gradle.kts`, `.github/workflows/build-app.yml`).**
  - Switched Android release builds from ephemeral CI `assembleDebug` (which generated a brand-new random debug signing certificate on every release and caused Android to reject in-place upgrades with a signature mismatch) to **`assembleRelease`** signed with a permanent 25-year RSA-2048 release keystore stored securely in GitHub Actions Secrets.
  - Activates full R8 code shrinking and resource stripping on the published APK, dramatically reducing download size while preserving all PDFBox, CameraX, and ML Kit reflection rules.
  - **One-time upgrade note:** If you are upgrading from `v2.2.0` or earlier (which used ephemeral debug signing), uninstall the old APK **one last time** before installing `v2.3.0`. Every future update (`v2.4.0+`) will install smoothly in-place without uninstalling or losing any app data.
- **True In-App APK Downloader & Native PackageInstaller Handoff (`UpdateChecker.kt`, `MainActivity.kt`, `AndroidManifest.xml`).**
  - Added `REQUEST_INSTALL_PACKAGES` permission, in-app APK streaming with redirect handling and live download percentage progress (`UpdateChecker.downloadApk`), automatic Android 8+ "Install unknown apps" permission flow, and direct `FileProvider` handoff (`application/vnd.android.package-archive`) to Android's native PackageInstaller — with automatic browser fallback if offline or interrupted.

## 2.2.0

ZPDF Android Hybrid Neural + Flawless CameraX Document Scanner (Google ML Kit On-Device AI Scanner + Upgraded Zero-GMS CameraX Engine):

- **Primary Engine — On-Device Neural Document Scanner (`MainActivity.kt`, `build.gradle.kts`, `proguard-rules.pro`).**
  - Integrated Google ML Kit's 100% on-device neural Document Scanner (`GmsDocumentScanning`, `SCANNER_MODE_FULL`, `<200 KB` APK overhead): neural page segmentation (even on white-on-white desks), instant Auto-Snap, AI shadow/stain/finger removal, multi-page review, and direct PDF persistence into ZPDF's offline Bookshelf.
  - Automatically falls back to the built-in CameraX scanner on de-Googled devices (GrapheneOS / LineageOS / devices without Play Services), and both scanners are directly accessible in the **Tools** sheet.
- **Upgraded Built-In CameraX Scanner Engine (`DocumentScannerEngine.kt`, `CameraScannerActivity.kt`).**
  - **Pixel-Accurate `FILL_CENTER` Mapping**: Transforms normalized sensor coordinates through the exact `PreviewView` `FILL_CENTER` crop/scale matrix so the live glowing quad aligns pixel-for-pixel on every phone aspect ratio (`16:9`, `19.5:9`, `20:9`).
  - **Largest Connected-Component Blob Isolation**: Runs BFS flood-fill (preferring center-overlapping paper) so desk glare, coffee mugs, and table edges never pull the 4 corners off the document.
  - **Local Illumination-Normalization Shadow Removal**: Estimates a smooth background lighting envelope and normalizes per-pixel luminance so harsh phone shadows vanish into crisp flatbed-white paper in both **B&W Scan** and **Magic Color** modes.
  - **Floating 2.5× Corner Magnifier Loupe & Tap-to-Focus**: Shows a circular 2.5× magnified crosshair loupe whenever dragging any crop corner handle, plus hardware **Tap-to-Focus & Auto-Exposure** (`FocusMeteringAction`) with a visual focus ring.

## 2.1.0

ZPDF Android Pro Live Document Scanner — Real-Time Edge Detection, Auto-Snap, Interactive 4-Corner Perspective Dewarp & Flatbed Scan Filters:

- **Live CameraX Document Viewfinder with Real-Time Edge & Quad Detection (`CameraScannerActivity.kt`, `DocumentScannerEngine.kt`).**
  - Replaced the basic system camera handoff with a native full-screen **CameraX** live scanner featuring `<4ms` real-time luma/Sobel document edge detection and a glowing animated polygon overlay (`LiveEdgeOverlayView`).
- **Stability-Based Auto-Snap + Flash/Torch & Manual Shutter (`CameraScannerActivity.kt`).**
  - Automatically locks onto steady documents (`"Point at document"` → `"Hold still… auto-snapping"` → **Auto-Captures!**) with a live progress bar, **Auto-Snap ON/OFF** toggle, **Flash/Torch** toggle, and a 72dp tactile manual shutter button.
- **Interactive 4-Corner Perspective Dewarp & 4 Pro Scan Filters (`DocumentScannerEngine.kt`, `CameraScannerActivity.kt`).**
  - After each snap, fine-tune the auto-detected corners with 4 draggable `48dp` corner handles (`InteractiveQuadCropView`), apply exact 4-point projective homography perspective flattening (`Matrix.setPolyToPoly`), rotate 90°, preview **Magic Color**, **B&W Scan** (flatbed-grade), **Grayscale**, or **Original** filters live, and batch-capture multi-page PDFs 100% offline.

## 2.0.0

ZPDF 2.0 — The Ultimate 100% Offline Acrobat-Killer Suite (Android R8 Shrinking, Native Offline EPUB & DOCX, Interactive AcroForm Filling, Saved Signatures Library, Offline Compress & AES-256 Encrypt, Two-Way LAN Reading Sync, QR Deep-Link Pairing & Desktop 600 DPI Viewport Tiling):

- **Interactive AcroForm Filling & Flattening on Android (`MobilePdfTools.kt`, `OfflinePdfActivity.kt`).**
  - Inspect and fill real PDF `PDAcroForm` text fields, checkboxes, radio buttons, and choice dropdowns 100% offline, with an optional **Flatten form fields** toggle to permanently lock entries into the PDF.
- **Saved Reusable Signatures Library (`SignatureStore.kt`, `InkOverlayView.kt`, `OfflinePdfActivity.kt`).**
  - Draw your signature once on a dedicated pad, store it locally as normalized vector paths, and stamp it onto any future PDF with a single tap.
- **100% Offline PDF Compress & AES-256 Password Protection (`MobilePdfTools.kt`, `MainActivity.kt`).**
  - Added **Compress / Shrink PDF** (downsamples & JPEG-optimizes oversized embedded images on-device) and **Password-Protect PDF (AES-256)** (`StandardProtectionPolicy`, 256-bit) directly in the Android **Offline PDF Tools** sheet.
- **Native 100% Offline `.epub` & `.docx` Engines + R8 APK Shrinking (`DocumentEngine.kt`, `build.gradle.kts`, `proguard-rules.pro`, `AndroidManifest.xml`).**
  - Added pure-Kotlin offline `EpubOfflineDocument` (OPF spine + chapter TOC + search + TTS) and `DocxOfflineDocument` (`word/document.xml` + heading TOC + search + TTS), raised Android high-DPI zoom rendering to `3840px`, and enabled R8 code & resource shrinking (`isMinifyEnabled = true`, `isShrinkResources = true`) for a 35–50% smaller, faster APK.
- **Two-Way LAN Reading Progress Sync & QR Deep-Link Pairing (`pdfmanager/gui.py`, `pdfmanager/server/reader_routes.py`, `CompanionSync.kt`, `MainActivity.kt`).**
  - Added `GET/POST /api/companion/sync` on ZPDF Desktop and **Sync Reading Positions & Favorites** in Android's Desktop Companion Hub, plus `zpdf://pair?url=...` 1-scan QR deep-link pairing.
- **Desktop C++ Turbo Renderer 600 DPI Viewport Tiling (`pdfmanager/turborender.py`, `pdfmanager/server/reader_routes.py`).**
  - Added optional normalized `clip=(x0, y0, x1, y1)` viewport tile rendering on `/api/render/page` allowing crisp up-to-600 DPI zoomed tiles on giant architectural blueprints with minimal RAM.

## 1.9.0

ZPDF Acrobat-Killer Companion Suite — Zero-Typing Desktop ↔ Android LAN Sync, Offline Fill & Sign Text/Date Stamps, Read Out Loud (TTS) & Offline Page Organizer:

- **Zero-Typing Desktop ↔ Android LAN Companion Hub (`pdfmanager/lan_beacon.py`, `pdfmanager/gui.py`, `CompanionSync.kt`, `MainActivity.kt`, `OfflinePdfActivity.kt`).**
  - Added a privacy-safe UDP LAN auto-discovery beacon (port `48765`, never broadcasts auth tokens) so ZPDF Android finds running ZPDF Desktop PCs on Wi-Fi automatically in `<750ms`.
  - Added the **Desktop Companion Hub** sheet on Android: tap any discovered PC to pair, **Pull Open Desktop Tabs** directly onto your phone for 100% offline reading, or **Send to Desktop** from Home, Bookshelf long-press, or the Reader Settings sheet to beam any local PDF/scan straight into a live Desktop tab.
- **100% Offline Fill & Sign — Typed Text / Date / Initials Stamps + Vector Ink (`InkOverlayView.kt`, `MobilePdfTools.kt`, `OfflinePdfActivity.kt`).**
  - Added **Text / Date** stamp mode alongside Pen and Highlighter: tap anywhere on a PDF page to place custom text, initials, or one-tap Today's Date, burned permanently as crisp PDF vector text (`PDType1Font.HELVETICA_BOLD`) with unified Undo.
- **100% Offline Read Out Loud (`OfflinePdfActivity.kt`).**
  - Added native Android `TextToSpeech` voice playback with floating mini-player, speed control (`1.0x`–`1.75x`), and automatic page-turning — zero cloud TTS or subscriptions.
- **100% Offline Page Organizer (`MobilePdfTools.kt`, `OfflinePdfActivity.kt`).**
  - Added **Organize** mode inside the 3-column Thumbnail Grid sheet to **Rotate 90°**, **Move Left/Right**, and **Delete** pages on-device and save a brand-new organized PDF.

## 1.8.0

ZPDF Android Complete GUI — In-App Software Update Checker, App Settings & Cache Management:

- **In-App Software Update Checker & Home Update Banner (`UpdateChecker.kt`, `MainActivity.kt`).**
  - Added privacy-respecting GitHub Releases update checker (`ZPDF-releases/releases/latest`, 24h auto-check cooldown with user toggle, zero telemetry, graceful offline fallback).
  - Surfaces a dismissible **Update Available** banner on the Home screen with one-tap **Download APK** and release notes access.
- **Complete App Settings & About Bottom Sheet (`MainActivity.kt`, `RecentDocsStore.kt`, `OfflinePdfActivity.kt`).**
  - Added a dedicated **App Settings & Updates** sheet accessible from the Home header (`ic_zpdf_settings`) covering: Version & Check for Updates, Daily Auto-Check toggle, Default Reading Mode & Theme, Desktop LAN Companion URL, Storage Cache size + **Clear Cache** + **Clear Recents** (with confirmation), and Privacy/About info.
  - Completed `UiTokens` + `RippleDrawable` + vector icon migration across the Offline PDF Tools sheet, Companion Back chip, and all remaining Reader dialogs (zero structural emojis anywhere in the app).

## 1.7.0

ZPDF Android 4.0 (Phase 3) — Offline Freehand Ink / Highlighter / Signature, Camera Scan to PDF & Offline Merge/Split Quick Tools:

- **Offline Vector Ink, Highlighter & Signature Saving (`InkOverlayView.kt`, `MobilePdfTools.kt`, `OfflinePdfActivity.kt`).**
  - Added interactive freehand **Draw / Highlight / Sign PDF** mode directly over the rendered PDF page with normalized `[0..1]` coordinate mapping, color swatches, translucent highlighter (`PDExtendedGraphicsState` alpha), Undo/Clear, and permanent vector burning into a saved PDF copy (`Save PDF`).
- **On-Device Camera Document Scanner & Offline PDF Power Tools (`MobilePdfTools.kt`, `MainActivity.kt`, `res/xml/file_paths.xml`).**
  - Added **Tools** bottom sheet on Home with 100% offline **Camera Scan to PDF** (multi-page camera capture via `FileProvider` + document contrast boost), **Photos to PDF** (multi-image gallery picker), **Merge PDFs** (`PDFMergerUtility`), and **Split / Extract Pages** (`1-3, 5`).
- **UI/UX Pro Max GUI Rework (`UiTokens.kt`, 16 Vector Drawables, `MainActivity.kt`, `OfflinePdfActivity.kt`, `themes.xml`).**
  - Replaced all emoji/text icons with a cohesive 24dp Lucide-style Android Vector Drawable icon set (`ic_zpdf_*.xml`) and official ZPDF seal logo in the Home header.
  - Enforced `>= 48×48dp` Android touch targets, tactile `RippleDrawable` press states on every button/chip/card, WCAG AA `>= 4.5:1` dark-mode contrast tokens (`UiTokens.kt`), descriptive `contentDescription` accessibility labels, and reduced-motion awareness.

## 1.6.0

ZPDF Android 3.0 — 100% Offline Full-Text Search, Table of Contents Drawer, Password-Protected PDF Unlock & Copyable Page Text:

- **Offline PDF Text, Outline & Decryption Engine (`DocumentEngine.kt`, `build.gradle.kts`).**
  - Integrated lightweight `pdfbox-android` (pure JVM, zero native ABI bloat) with lazy on-demand loading so unencrypted PDFs still open instantaneously.
  - Added **Password-Protected PDF Unlock** (`PdfPasswordRequiredException` → password prompt → offline decryption into ephemeral cache cleared on close).
  - Added per-page cached **Full-Text Search** with context snippets & match counts (for both PDFs and Markdown/Text files) and nested **Table of Contents (Outline)** extraction (PDF bookmarks + Markdown `#` headings).
- **Material 3 Search, TOC & Selectable Text Bottom Sheets (`OfflinePdfActivity.kt`).**
  - Added **🔍 Search** button directly in the floating top bar with highlighted match snippets and 1-tap jump to page.
  - Added **☰ Contents** nested chapter drawer (also accessible via long-press on `▦`) and **T Copy Text** sheet with selectable Unicode text, **Copy All**, and **Share Text**.

## 1.5.0

ZPDF Android 2.0 — Material 3 Native Home & Bookshelf, Pro Offline Reader 3.0 & Offline Multi-Format Engine:

- **Native Material 3 Home & Bookshelf (`MainActivity.kt`, `RecentDocsStore.kt`, `res/values/themes.xml`).**
  - Replaced the static WebView start card with a dark-first Material 3 native library (`#0E1117` canvas, `#161B22` elevated cards, `#EA4335` ZPDF crimson accent) featuring cached cover thumbnails, reading progress bars, persistent SAF permissions (`takePersistableUriPermission`), live search, filter chips (`All`, `★ Favorites`, `PDF`, `CBZ & Docs`), extended `+ Open File` FAB, and seamless Desktop LAN Companion mode.
- **Pro Native Offline Reader 3.0 (`OfflinePdfActivity.kt`).**
  - Added **Continuous Vertical Scroll** mode (default) alongside **Page Flip (LTR)** and **Manga (RTL)** modes, backed by a memory-bounded `PageBitmapCache` (`LruCache`) and background neighbor prefetch (`+1`, `+2`, `-1`).
  - Upgraded `ZoomPdfImageView` with clamped panning, smart double-tap zoom (`1× ↔ 2.5×` centered on tap), high-DPI zoom re-rasterization up to `3000px`, and tap-center **Immersive Fullscreen** mode.
  - Added floating translucent pill toolbars, a **Material 3 Reading Settings Bottom Sheet** (Light / Sepia / Night / AMOLED Black themes, Auto-Crop White Margins, Rotate 90°, Keep Screen On, Share), and a **3-column Page Thumbnail Grid** jump sheet.
- **Offline Multi-Format Document Engine (`DocumentEngine.kt`, `AndroidManifest.xml`).**
  - Added unified 100% offline support for **PDF**, **CBZ comics/manga** (natural page sorting), **Images** (PNG/JPG/WEBP/BMP), and **Text/Markdown** (`.txt`/`.md`/`.csv`/`.json`/`.log`) with automatic border-luminance white-margin cropping.

## 1.4.1

Android App Launcher Icon & Instant Cold-Start Fix:

- **ZPDF Adaptive & Legacy Android Launcher Icons (`mobile/android/app/src/main/res/`, `AndroidManifest.xml`).**
  - Added full Android adaptive launcher icons (`mipmap-anydpi-v26/ic_launcher.xml`, `ic_launcher_round.xml`, red-coral gradient background, and monochrome themed icon) plus crisp `mdpi`–`xxxhdpi` PNGs generated directly from ZPDF's Chinese-brush seal icon (`appicon.py`), and wired `android:icon` and `android:roundIcon` in `AndroidManifest.xml`.
- **Instant Cold-Start Home Screen — Zero Black-Screen Hang (`MainActivity.kt`).**
  - Fixed a real-device startup hang where WebView tried to connect to the emulator-only address `http://10.0.2.2:8765/` and sat on a black screen for 60+ seconds waiting for TCP timeout.
  - `MainActivity` now paints the ZPDF Mobile Home screen immediately on launch (with Android 15 edge-to-edge system-bar insets), opens incoming PDF `ACTION_VIEW` intents directly in the 100% offline native `OfflinePdfActivity`, and probes user-configured desktop LAN URLs with a fast 2.5-second non-blocking timeout.

## 1.4.0

Universal File Format Engine (30+ File Types Across Every ZPDF Feature):

- **Universal On-the-Fly Document Adapter (`universal.py`, `server/reader_routes.py`, `gui.py`).**
  - Added `pdfmanager/universal.py` with a 150 MB thread-safe LRU cache converting **30+ file types** transparently into PDFs so **every** ZPDF feature (Reader, Turbo C++ Render, Cross-Page Find, Kokoro-82M Read-Aloud, Study/Anki, Obsidian KB Bundle, Smart Redline Diff, OCR, Translation, Annotations, Redaction, Signing, and Bookshelf FTS5/RAG) works seamlessly on:
    - **Office**: `.docx`, `.doc`, `.xlsx`, `.xls`, `.pptx`, `.ppt`, `.odt`, `.ods`, `.odp`, `.rtf` (with pure-Python offline XML/RTF fallbacks when LibreOffice is absent).
    - **Text, Markdown, Data, Web & Email**: `.txt`, `.md`, `.markdown`, `.csv`, `.tsv`, `.json`, `.xml`, `.yaml`, `.yml`, `.log`, `.html`, `.htm`, `.eml`.
    - **E-Books & Comics**: `.epub`, `.fb2` (FictionBook XML), `.cbz`, `.cbr`.
    - **Multi-Page Scans & Images**: `.tif`/`.tiff` (all frames), `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.gif`.
    - **CAD**: `.dxf`, `.dwg`.
  - Added `POST /api/convert/universal` for browser drag-and-drop & file-picker conversion with static safe filename mapping.
- **Universal Bookshelf, Cover Thumbnails & FTS5 Search (`bookshelf.py`, `library_index.py`, `static/tabs.js`, `static/reader.js`, `static/tools.js`).**
  - Expanded Bookshelf scanning, cover thumbnail generation, SQLite FTS5 indexing, *Ask Your Bookshelf* RAG, and Reader/desktop Open dialogs to support all document, office, e-book, comic, email, CAD, and multi-page TIFF formats.

## 1.3.0

Real-World Hardening Pass — Asymmetric Column Guard, Live In-Canvas Reflow Preview, Auto-OCR Broken-Encoding Rescue, Idle Memory Trimmer & Android Offline Reader 2.0:

- **Asymmetric Wide-to-Narrow Column Cascade Guard (`textedit/rewrite.py`).**
  - Added target-column width verification inside `_cascade_chain()` so overflowing lines from a wide main column never bleed into a narrower sidebar or past the page margin.
- **Live In-Canvas Paragraph Reflow Auto-Height & Line-Delta Preview (`static/textedit-ui.js`).**
  - The inline paragraph editor now auto-expands in place on every keystroke and displays a live reflow line-delta pill (`+N lines · will reflow` / `−N lines · pulls up` / `Exact fit`).
- **One-Click Auto-OCR Broken-Encoding Rescue (`turborender.py`, `server/reader_routes.py`, `gui.py`, `static/textedit-ui.js`).**
  - Added `POST /api/text/rescue-ocr` (`turborender.ocr_region()`) to rasterize a single broken-encoding paragraph crop at 240 DPI in C++ PDFium and recover clean Unicode via offline RapidOCR/Tesseract, surfaced automatically as a `🔧 OCR Rescue` button whenever broken `/ToUnicode` (`U+FFFD` / PUA) glyphs are detected.
- **Idle Memory Trimmer (`turborender.py`).**
  - Added `turborender.trim_idle()` to release pooled C++ `PdfDocument` handles and shrink the bitmap cache after inactivity.
- **Android Offline Reader 2.0 (`mobile/android/.../OfflinePdfActivity.kt`).**
  - Added persistent per-document offline Bookmarks (`★` toggle + long-press jump list), an interactive `SeekBar` page scrubber for large PDFs, and 3-way `Light → Sepia → Night` hardware reading themes.

## 1.2.1

Chained N-Column Cascade, Fallback Metric Calibration, Turbo Cross-Page Find & Android Swipe/Resume Polish:

- **Chained N-Column Cascade Reflow (`textedit/rewrite.py`).**
  - Upgraded multi-column cascade from 1-hop (`Col 1 → Col 2`) to a recursive atomic N-column cascade chain (`Col 1 → Col 2 → Col 3 → ...`) preserving 100% original fonts, glyphs, and kerning across 3+ column layouts.
- **Smart-Punctuation Downgrade & Fallback Font Metric Calibration (`textedit/extract.py`, `textedit/rewrite.py`).**
  - Added `_downgrade_punctuation()` to replace undrawable smart quotes/dashes/ellipsis with ASCII equivalents only when the fallback font lacks those codepoints, and added visual width-ratio metric calibration (`[0.90, 1.10]`) for `SIMILAR` fallback fonts to preserve original magazine line rhythm.
- **Turbo Engine 2.1: Cross-Page C++ Find & Edge-Scroll Page Turning (`turborender.py`, `server/reader_routes.py`, `gui.py`, `static/reader.js`).**
  - Added `GET /api/render/find` (`turborender.find_next_page()`) for instant cross-page native C++ `Ctrl+F` (`Enter` / `Shift+Enter` + `‹`/`›` match-page buttons with wrap-around) and edge-scroll wheel page turning when at the top/bottom of a page.
- **Android Offline Reader 1.1 (`mobile/android/.../OfflinePdfActivity.kt`).**
  - Added horizontal swipe-left / swipe-right page turning (`onFling` when unzoomed) and persistent per-document last-read page resume via `SharedPreferences`.

## 1.2.0

Complex Multi-Column Reflow & Broken-Encoding Rescue Engine:

- **Spanning-Banner-Resilient Vertical-Gutter Column Detection (`textflow.py`).**
  - Replaced full-page X-projection in `Flow.next_column()` and `Flow.top_column()` with `_detect_column_strips()`, which splits lines at internal column gutters and filters out full-width headlines, mastheads, pull-quotes, and running footers — enabling smooth multi-column overflow across 2-column and 3-column magazine, newspaper, and academic layouts.
- **Multi-Paragraph Column Cascade Reflow (`textflow.py`, `textedit/rewrite.py`).**
  - Added atomic `Flow.move_xy()` content-stream `Tm` translation so editing **any** paragraph in a column (not just the last one) smoothly cascades overflowing lower paragraphs from the bottom of Column 1 to the top of Column 2 while shifting Column 2's text and annotations down — preserving 100% original fonts, glyphs, and kerning byte-for-byte.
- **Broken-Encoding & Missing-ToUnicode Rescue (`textflow.py`, `textedit/extract.py`, `textedit/rewrite.py`).**
  - Added whole-show content-stream removal (`Flow.dropped_shows`) in `Flow.take_out()` so paragraphs drawn with broken/variable-width CMaps or missing `/ToUnicode` tables are cleanly removed in place instead of falling back to opaque cover boxes.
  - Added `_repair_broken_text()` to decompose compatibility ligatures (`ﬁ`/`ﬂ`/`ﬀ`/`ﬃ`/`ﬄ`/`ﬅ`/`ﬆ`), strip zero-width/BOM/`U+FFFD` garbage, and normalize non-breaking spaces before font matching and reflow.
- **Column-Aware Reader Selection & Feedback (`static/textedit-ui.js`).**
  - Guarded paragraph selection in multi-column layouts against absorbing full-width spanning headlines above a column, and surfaced `cascaded` and `encoding_repaired` status notes in the Reader UI.

## 1.1.1

Turbo Native C++ Render Engine 2.0 (Persistent Handle Pool, Background Prefetch, Interactive Viewport & Native C++ Find-in-Page):

- **Persistent C++ `PdfDocument` Handle Pool & Zero-Temp-Dir Fast Path (`turborender.py`, `server/reader_routes.py`).**
  - Keeps up to 4 open C++ PDFium document handles in a thread-safe LRU pool (never caching password-protected files), eliminating per-page xref table re-parsing on massive CAD and 500+ page PDFs, and bypasses temporary directory creation for native `.pdf` files.
  - Expanded the bounded bitmap LRU cache to 64 pages / 96 MB with native C++ rotation (`0°/90°/180°/270°`), HTTP `ETag` / `304 Not Modified` support, and `X-Pdfm-Render-Ms` / `X-Pdfm-Cache` latency telemetry headers.
- **Background Neighbor Prefetch Worker (`turborender.py`).**
  - Silently warms adjacent pages (`+1`, `+2`, `-1`) on a daemon worker thread so forward and backward page flips hit RAM in < 2 ms.
- **Native C++ Text Extraction & Find-in-Page Highlight Boxes (`turborender.py`, `server/reader_routes.py`, `gui.py`).**
  - Added `GET /api/render/text` backed by C++ `PdfTextPage` for one-click **Copy Page Text** and live rotation-aware **Find-in-Page (`Ctrl+F`)** highlight boxes overlaid directly on the C++ raster image.
- **Turbo Viewport 2.0 (`static/reader.js`, `static/reader-render.js`, `static/reader.css`).**
  - Added a 24-page client-side LRU Blob cache, `AbortController` cancellation for rapid page scrubbing, direct page-jump input, `Home`/`End` nav, interactive zoom (`+`/`−`/`Ctrl+Wheel`), Fit Page (`0`), Fit Width (`W`), click-drag panning, auto-sharpening up to 300 DPI when zoomed in, Rotate (`R`), Night Mode (`N`), live latency pill, and a subtle Turbo hint when opening 250+ page PDFs.

## 1.1.0

Native Offline Android PDF Reader & Turbo C++ PDFium Render Mode:

- **Standalone Offline Native Android PDF Reader (`mobile/android/.../OfflinePdfActivity.kt`, `MainActivity.kt`, `AndroidManifest.xml`).**
  - Upgraded the Android APK so it works **100% offline in Airplane Mode** using Android's native C++ `PdfRenderer` — with pinch-to-zoom & pan, double-tap fit reset, jump-to-page, hardware Night Mode color inversion, and automatic offline fallback when opening PDFs away from your desktop Wi-Fi.
- **Turbo Native Render Mode for Massive & CAD PDFs (`turborender.py`, `server/reader_routes.py`, `gui.py`, `static/reader.js`, `static/reader-render.js`, `static/reader.css`, `static/pdfjs.js`).**
  - Added C++ PDFium server-side page rasterization (`GET /api/render/page`) backed by a bounded thread-safe LRU cache (32 pages / 48 MB cap) serving crisp WebP/PNG renders with next-page prefetching.
  - Added **Turbo Native Render (PDFium C++ — CAD / Huge PDFs)** in the Reader More menu & `Ctrl+K` Command Palette (`100–260 DPI`, keyboard arrows, `Escape` to exit back to PDF.js at the synced page).
  - Enabled hardware-accelerated PDF.js canvas rendering (`enableHWA: true`) in `pdfjs.js`.

## 1.0.0

**ZPDF 1.0.0 — Milestone Stable Release:**

- **Complete 100% Offline Document, Book & Manga Studio.**
  - Brings together the full suite built and hardened across `v0.60–v0.99`: Universal PDF/EPUB/CBZ/CBR/CAD Reader, **Bookshelf 2.0** (Continue Reading, Favorites, Custom Tags, Offline Auto-Tagging, Persistent SQLite FTS5 Search & *Ask Your Bookshelf* RAG), **Two-Way QR Phone Companion** (wireless scanner with thumbnails/reordering, file drop & *Grab from Desktop*), **Zero-Cloud Kokoro-82M Neural Read-Aloud & `.wav` Audiobook Export**, **Smart Redline Contract Diff**, **Study & Research Mode** (Anki `.tsv`/`.csv` flashcards & Study Guides), **Obsidian / Notion Knowledge-Base Bundles** (`.zip`), **Batch Receipt & Invoice Extractor** (`.xlsx`/`.csv`), **Offline Manga Translation Studio** (RT-DETR v2 + `manga-ocr` + LaMa + Live Manga Lens + Batch Volume Translator), **PP-OCRv6 & Vision-LLM OCR**, and **Press-Room CMYK Preflight & CAD Takeoff**.
- **Documentation & Showcase Refresh (`README.md`).**
  - Updated `README.md` hero showcase and CLI reference for `v1.0.0` parity (`library-search`, `library-ask`, `translate-manga-batch`, `redline`, `audiobook`, `study`, `kb-bundle`, `receipts`, and `gui --lan`).

## 0.99.0

Batch Receipt & Invoice Extractor → Excel (`.xlsx`) / CSV:

- **Offline Receipt & Invoice Extraction Engine (`receipts.py`).**
  - Extracts `Vendor`, `Date` (normalized `YYYY-MM-DD`), `Invoice #`, `Currency`, `Subtotal`, `Tax`, `Total`, and `Confidence` from one or more PDFs or an entire folder using deterministic offline heuristics, with optional local-LLM refinement (`--ai`).
  - Exports to a styled Excel workbook (`.xlsx` with currency formatting & live `=SUM(...)` totals row) or UTF-8 `.csv` ledger.
- **Catalog Tool, Runner & CLI (`server/operations/catalog.py`, `server/operations/runner.py`, `static/app-core.js`, `cli/parser.py`).**
  - Added **Extract Receipts & Invoices → Excel / CSV** under the Convert tools group and `zpdf receipts file1.pdf [file2.pdf ...] -o expenses.xlsx [--format xlsx|csv] [--ai] [--json]`.

## 0.98.0

Obsidian / Notion Knowledge-Base Export Bundle (`.zip` with Markdown, YAML Frontmatter, Figures & Annotation Callouts):

- **Knowledge-Base Exporter (`markdown_export.py`).**
  - Added `export_knowledge_bundle()` building on `pdf_to_markdown()` to package clean YAML-frontmatter Markdown, extracted figures in `<stem>_assets/`, and PDF highlights & comments formatted as native **Obsidian callouts** (`> [!quote]`) or **Notion blockquotes** into a portable `.zip` archive.
- **In-Reader Shortcut, Command Palette, Catalog Tool & CLI (`server/reader_routes.py`, `gui.py`, `static/reader.js`, `server/operations/catalog.py`, `server/operations/dispatch.py`, `cli/parser.py`).**
  - Added `POST /api/export/kb-bundle`, **Export Markdown + Figures + Notes (Obsidian / Notion)…** in the Reader More menu & `Ctrl+K` Command Palette, **Obsidian / Notion Bundle (.zip)** in Convert tools, and `zpdf kb-bundle input.pdf -o bundle.zip [--style obsidian|notion] [-p 1-15] [--no-images] [--no-notes]`.

## 0.97.0

Study & Research Mode — Highlights & PDF Pages to Anki Flashcards (`.tsv`/`.csv`) & Study Guides (`.md`/`.pdf`):

- **Offline Study & Flashcard Engine (`study.py`).**
  - Extracts PDF highlights, sticky notes, definitions, and key factual sentences into Anki 2.1+ `.tsv` flashcards (with `#separator:tab`, `#tags column:3`, and `{{c1::...}}` cloze deletions), `.csv` decks, and structured `.md` / ReportLab `.pdf` Study Guides — 100% offline, with optional local-LLM Q&A synthesis (`--ai`).
- **In-Reader Shortcut, Command Palette, Catalog Tool & CLI (`server/reader_routes.py`, `gui.py`, `static/reader.js`, `server/operations/catalog.py`, `server/operations/dispatch.py`, `cli/parser.py`).**
  - Added `POST /api/study/export`, **Export Study Flashcards / Guide…** in the Reader More menu & `Ctrl+K` Command Palette (opens Study Guide PDFs directly in a new tab), **Study Guide & Anki Flashcards** in the Convert tools group, and `zpdf study input.pdf -o cards.tsv [--format tsv|csv|md|pdf] [-p 1-10] [--max-cards 40] [--ai]`.

## 0.96.0

Bookshelf 2.0 — Favorites (`★`), Custom Tags & Offline Smart Auto-Categorization:

- **Favorites & Custom Tags (`bookshelf.py`, `server/reader_routes.py`, `gui.py`).**
  - Added persistent per-book metadata (`bookshelf-meta.json`) with `toggle_favorite()` (`POST /api/library/favorite`) and `set_tags()` (`POST /api/library/tags`).
  - Upgraded `GET /api/library` (`scan_library()`) to enrich every book with `favorite` & `tags`, aggregate `all_tags` counts + `favorites_count`, and filter by `?tag=...`, `?favorite=1`, or text query (including tag names).
- **Offline Smart Auto-Tagging (`bookshelf.py`, `POST /api/library/auto-tag`).**
  - Added `suggest_tags_for_book()` and `auto_tag_library()` to classify PDFs, EPUBs, and CBZ/CBR manga offline into **Invoices & Receipts**, **Contracts & Legal**, **Research Papers**, **Textbooks & Study**, **Manuals & Specs**, **Reports & Finance**, **Manga / Comics**, and **E-Books** without overwriting your custom tags.
- **Bookshelf 2.0 Home UI (`static/tools.js`, `static/app.css`).**
  - Added clickable filter pills (`All`, `★ Favorites`, and per-tag counts), an **Auto-Tag** button in the Bookshelf header, per-card star toggles (`★`/`☆`), and inline tag chips with quick tag editing.

## 0.95.1

Command Palette Parity, Read-Aloud Live Captions, Click-to-Reindex & Companion Page Reordering:

- **Command Palette (`Ctrl+K`) Parity (`static/reader.js`).**
  - Added **Vision-LLM OCR / Translate page…**, **Read aloud (Audiobook player)**, and **Smart Redline with another PDF…** to the Reader Command Palette.
- **Read-Aloud Live Caption & Instant Controls (`static/reader.js`, `static/reader.css`).**
  - Added a compact live sentence caption in the floating Read-Aloud bar, instant re-speak when changing speed or Kokoro voice, and `Escape` to stop/hide the bar.
- **Bookshelf Click-to-Reindex & Continue Reading "Clear all" (`bookshelf.py`, `server/reader_routes.py`, `gui.py`, `static/tools.js`, `static/app.css`).**
  - Added `POST /api/library/index/rebuild` and made the FTS5 index badge clickable to force a fresh folder scan & index sync on demand.
  - Added `bookshelf.clear_all_progress()`, `{"all": true}` support on `POST /api/library/progress/clear`, and a **Clear all** button on the Continue Reading header.
- **Phone Companion Page Reordering (`static/mobile-drop.html`).**
  - Added `‹` / `›` reorder buttons on each snapped camera page thumbnail so pages can be reordered on the phone before bundling into a PDF.
- **CI Workflow Hygiene (`.github/workflows/build-app.yml`).**
  - Upgraded `actions/setup-java` and `gradle/actions/setup-gradle` to `v5` to clear Node.js 20 deprecation warnings.

## 0.95.0

Polish, Integration & Hardening Pass across Offline TTS, Phone Companion, Bookshelf FTS5, and Smart Redline:

- **Offline TTS & Read-Aloud Polish (`tts.py`, `models_manager.py`, `static/reader.js`, `static/reader-render.js`, `static/reader.css`).**
  - Added **Kokoro-82M Neural TTS** (`kokoro_tts`) as a one-click managed pack in the Offline Models Manager (`models_manager.py`), backed by a thread-safe cached singleton session and `tts.reset()` on model deletion.
  - Upgraded the in-Reader Read-Aloud player to automatically prefer Kokoro neural audio (`/api/tts/speak`) with a live **voice picker** and **Auto-turn** toggle when installed (falling back cleanly to browser/OS speech), and to stop playback automatically on tab switch or close.
- **Two-Way QR Phone Companion (`static/mobile-drop.html`, `server/reader_routes.py`, `gui.py`).**
  - Added camera page thumbnail previews with individual `×` remove buttons and automatic blob URL cleanup.
  - Added **3. Grab from Desktop** (`GET /api/companion/files`) so paired phones can download any document currently open in desktop ZPDF over local Wi-Fi.
- **Bookshelf, Continue Reading & FTS5 UX Polish (`bookshelf.py`, `server/reader_routes.py`, `gui.py`, `static/tools.js`, `static/app.css`).**
  - Added hover `×` dismiss buttons on Continue Reading cards (`POST /api/library/progress/clear`), a live FTS5 index badge (`N books · M p. indexed`), responsive `.shelf-head` wrapping, and `Enter` / `Shift+Enter` keyboard triggers in the Bookshelf box.
- **In-Reader Smart Redline Shortcut & PDF Summary Table (`redline.py`, `server/reader_routes.py`, `gui.py`, `static/reader.js`).**
  - Added a styled summary metrics table (`Total Changes | Modified | Added | Removed | Material`) to `redline.export_redline_pdf()`.
  - Added `POST /api/redline` and **Smart Redline with another PDF…** in the Reader menu to diff the current document against a revised PDF and open the Redline Review PDF directly in a new tab.

## 0.94.0

Zero-Cloud Neural Read-Aloud & Offline Audiobook (.wav) Export:

- **Offline TTS & Audiobook Engine (`tts.py`).**
  - Added `tts.extract_readable_sentences()`, `synthesize_wav()`, and `export_audiobook()` supporting **Kokoro-82M ONNX** (Apache-2.0 neural voices) with automatic fallback to native offline OS speech engines (Windows SAPI, macOS `say`, Linux `espeak-ng`) — zero cloud, zero network calls.
  - Concatenates per-page spoken WAV segments with natural 0.45 s page pauses into a single 16-bit PCM `.wav` audiobook.
- **Floating In-Reader Read-Aloud Player (`static/reader.js`, `static/reader.css`, `server/reader_routes.py`, `gui.py`).**
  - Added **Read aloud (Audiobook player)** in the Reader menu with a floating bottom player bar (Play/Pause, Prev/Next sentence, `0.75×–2.0×` speed selector, automatic page turn) backed by `GET /api/tts/status`, `POST /api/tts/page-text`, and `POST /api/tts/speak`.
- **Audiobook Export Tool & CLI (`server/operations/catalog.py`, `server/operations/dispatch.py`, `cli/parser.py`).**
  - Added **Export Audiobook (.wav)** under the Convert tools group and `zpdf audiobook input.pdf -o book.wav [-p 1-5] [--speed 1.0] [--voice af_heart]`.

## 0.93.0

Smart Redline Contract & Specification Diff:

- **Clause-by-Clause Smart Redline Engine (`redline.py`).**
  - Extracts logical clauses/paragraphs per page and computes word-level insertion/deletion redline spans between two PDF revisions.
  - Automatically flags **material numeric, currency, percentage, payment-term, and date changes** (e.g. `Net 30` → `Net 60`, `$10,000` → `$12,500`, `15%` → `20%`).
  - Exports structured **Redline Review Reports** to `.pdf` (red strikethrough deletions + green bold insertions), standalone `.html`, and GitHub-Flavored `.md`.
  - Optional offline **AI Change & Risk Summary** via your configured local LLM (`assistant._chat()`).
- **Catalog Tool & CLI (`server/operations/catalog.py`, `server/operations/runner.py`, `cli/parser.py`).**
  - Added **Smart Redline Diff (Contracts & Specs)** under the Combine tools group and `zpdf redline old.pdf new.pdf -o redline.pdf [--format pdf|html|md] [--explain] [--json]`.

## 0.92.0

Instant QR "Phone ↔ Desktop" Wireless Scanner & AirDrop-Style File Drop:

- **Pure-Python QR Code Pairing (`qrcode_svg.py`, `gui.py`, `static/tools.js`, `static/app.css`).**
  - Added `qrcode_svg.make_qr_svg()` (backed by ReportLab's built-in QR encoder — zero new dependencies, zero cloud calls) and `GET /api/companion/qr`.
  - Added a **Connect Phone** button on Home that opens a QR pairing modal with scannable LAN QR code, copyable URL, and `--lan` status guidance.
- **Zero-Install Mobile Companion Page (`static/mobile-drop.html`, `server/reader_routes.py`).**
  - Added `GET /mobile-drop` and `POST /api/companion/drop`: scan the QR code from any iOS or Android camera to snap multi-page document photos (bundled automatically into a clean PDF and popped open on desktop) or wirelessly drop PDF/EPUB/CBZ/CBR files straight into desktop ZPDF over local Wi-Fi.

## 0.91.0

Persistent SQLite FTS5 Library Index & Offline "Ask Your Bookshelf" RAG:

- **Incremental SQLite FTS5 Library Index (`library_index.py`, `bookshelf.py`).**
  - Replaced per-query linear scanning with a persistent `mtime_ns`-cached SQLite FTS5 index (`library-index.sqlite`) using `unicode61` tokenization and BM25 relevance ranking for sub-20 ms full-text search across thousands of PDFs & EPUBs.
  - Only new or modified files are re-indexed; deleted files are pruned automatically.
- **"Ask Your Bookshelf" Offline RAG (`library_index.py`, `server/reader_routes.py`, `gui.py`, `cli/parser.py`, `static/tools.js`, `static/app.css`).**
  - Added `POST /api/library/ask` and `GET /api/library/index/status`: retrieves the highest-ranked BM25 excerpts across your Bookshelf folders and sends them to your local Ollama / OpenAI-compatible LLM for grounded answers with inline `[1]` citations.
  - Added an **Ask AI** button in the Home Bookshelf header displaying the answer and clickable `[Book · p. N]` citation chips that jump directly to the cited page in the Reader.
  - Added `zpdf library-search <query>` and `zpdf library-ask <question>` CLI subcommands.

## 0.90.0

Track B + Track C — Batch Manga Volume Translator & Offline Library Full-Text Search:

- **Batch Manga Volume Translator (`translate/manga.py`, `server/reader_routes.py`, `server/operations/catalog.py`, `server/operations/dispatch.py`, `cli/parser.py`, `static/app-core.js`).**
  - Added `translate_manga_batch()` supporting folders or multi-file lists of `.cbz`, `.cbr`, and `.pdf` chapters with natural sorting, per-chapter fault isolation, RTL `ComicInfo.xml` tagging, and `.cbz` or `.pdf` export.
  - Added `POST /api/translate/manga-batch` (multipart uploads → `.cbz`/`.pdf`/`.zip`, or JSON local-folder batch), the **Batch Manga Volume Translator** tool in the Convert catalog, and `zpdf translate-manga-batch <inputs...> --from ja --to en --format cbz`.
- **Offline Library Full-Text Search (`bookshelf.py`, `server/reader_routes.py`, `gui.py`, `static/tools.js`, `static/app.css`).**
  - Added `bookshelf.search_library(query, limit=50)` scanning all `.pdf` (via `pypdf`) and `.epub` (via `epub._ChapterParser`) books across configured Bookshelf folders completely offline.
  - Added `GET /api/library/search?q=...` and an **Inside text** toggle button in the Home Bookshelf header displaying highlighted `<mark>` snippets and page badges that jump directly to the matching page & search term in the Reader.

## 0.89.0

Track A — Persistent Reading Progress, Continue Reading Bookshelf & One-Click Vision-LLM Reader Tool:

- **Persistent Per-Book Reading Progress (`bookshelf.py`, `server/reader_routes.py`, `gui.py`, `static/reader-render.js`, `static/reader-nav.js`).**
  - Added `bookshelf.save_progress()`, `get_progress()`, and `list_recent_progress()` backed by atomic `reading-progress.json` (up to 500 books).
  - Added `GET` / `POST /api/library/progress` endpoints and attached saved progress to `/api/library` and `/api/library/open`.
  - Reader automatically saves page number, total pages, zoom, RTL manga mode, and two-page spread mode on page changes (debounced 600 ms) and restores them when reopening from Home or Bookshelf.
- **Continue Reading Strip & Bookshelf Progress Bars (`static/tools.js`, `static/app.css`).**
  - Added a **Continue Reading** horizontal strip on Home showing the most recently read PDFs, EPUBs, and CBZ/CBR manga with cover thumbnails, page/percentage counters, and accent progress bars.
  - Added progress bars and `p. X/Y · Z%` labels directly on Bookshelf cover cards.
- **One-Click Vision-LLM OCR / Translate Page (`static/reader.js`).**
  - Added **Vision-LLM OCR / Translate page…** to the Reader menu wired directly to `/api/ai/vlm-ocr` with model presets (`translategemma:4b`, `qwen2.5vl:7b`, `translategemma:12b`, `llama3.2-vision:11b`), OCR vs. Translate mode, target language selector, optional custom prompt, and one-click Copy output.

## 0.88.1

Audit Polish, LAN Companion CLI Wiring, Resource Hygiene & Update/CLI Fixes:

- **LAN Companion CLI (`cli/parser.py`, `cli/commands_multi.py`, `gui.py`).**
  - Wired `--lan` flag on `zpdf gui` and `zpdf view` through `launch()`, `run_desktop()`, `run_app_window()`, and `serve()` to `make_server(..., lan=True)`.
  - Added offline-safe `_detect_lan_ip()` (via `socket.getaddrinfo`) so `/api/companion/info` and the terminal banner report the host's real LAN IPv4 address instead of `127.0.0.1` when `--lan` is active.
- **Server Concurrency & Memory Hygiene (`server/common.py`, `gui.py`, `compare.py`, `comments.py`, `redactcontent.py`, `static/tools.js`, `static/scan-ui.js`, `static/sign.js`).**
  - Deduplicated `OpenFiles.add()` via reverse path lookup so re-opening the same file reuses its existing token instead of accumulating entries.
  - Synchronized `handler.pages` updates/removals with `pages_lock` across `_token_ok`, `_bye`, and `wait_until_closed`.
  - Closed remaining PDFium `PdfPage` and `textpage` handles in `try/finally` blocks in `compare._load()`, `comments.py`, and `redactcontent.py`.
  - Revoked temporary `URL.createObjectURL` blobs on removal/reset/unload in `tools.js`, `scan-ui.js`, and `sign.js`.
- **Update & CLI Parser Fixes (`update.py`, `cli/parser.py`).**
  - Fixed `update.release_asset_candidates()` to prefer the source zip bundle (`ZPDF-<version>-windows.zip` with `pyproject.toml`) for `pip` installs on macOS/Linux instead of `.dmg`/`.AppImage`.
  - Scoped `_leading_dash_ranges()` to page-range flags (`-p`, `--pages`, `--ranges`, `--remove`) so filenames or passwords starting with `-<digit>` (e.g., `-2026-report.pdf`) are never rewritten.

## 0.88.0

Deep 3-Track Stability, Security & Correctness Hardening Pass across Frontend/Reader, Core PDF, Server/Watch/CLI, and Android Companion:

- **Frontend & Reader Runtime Fixes (`static/reader.js`, `static/settings.js`, `static/tabs.js`, `static/reader.css`, `static/reader-render.js`, `static/checkocr.js`, `static/reader-save.js`, `static/tools.js`).**
  - Added missing `Reader.currentPage` getter — fixes Translate Page (`"Translate page undefined"`), Live Manga Lens always translating page 1, Live Bilingual Split View (`"Page undefined"`), and Redact page fallback.
  - Fixed Offline AI model download progress crash (`aiDlUi.say` → `aiDlUi.message` to match `followJob()`).
  - Fixed Workspace Sessions end-to-end: added `X-Pdfm-Token` auth + `res.ok` check in `tabs.js` and added `HandlerBase._json(body)` in `server/common.py` (previously HTTP 403/500).
  - Fixed RTL two-page manga spread CSS (`display: flex; justify-content: center; flex-direction: row-reverse`).
  - Fixed floating mobile bottom dock never showing (wired `_syncMobileDock` when `eventBus` initializes in `reader-render.js`).
  - Fixed `_translateLanguages()` calling nonexistent `/api/ops` → `/api/operations`, undefined `this.annotOpen` in `checkocr.js`, unchecked `/api/keep` response in `reader-save.js`, and uncaught async errors in Bookshelf handlers.
- **Core PDF & Security Hardening (`redact.py`, `core/security.py`, `core/pages.py`, `sheetsets.py`, `certsign.py`, `organize.py`, `office.py`, `pdfacheck.py`).**
  - Fixed `core.PDFIUM_LOCK` deadlock/leak across `yield` in `redact._iter_render_redacted()` and wrapped `sheetsets.py` PDFium calls in `core.PDFIUM_LOCK` (with safe handle cleanup).
  - Fixed silent data loss in in-place `compress(..., target_mb=..., keep_smaller=True)` and unhandled `pikepdf.PasswordError` on owner-password-only PDFs in `core/security.py`.
  - Sanitized `split(prefix=...)` against path traversal outside `outdir` + 0-page guards, normalized naive PDF `/M` dates to UTC in `certsign.verify()`, blocked `str.format` attribute/index traversal in `organize.format_name()`, and resolved input paths before LibreOffice/veraPDF subprocess calls.
- **Server, Watch Folder, CLI & Android Companion (`gui.py`, `cli/common.py`, `watchfolders.py`, `watch.py`, `MainActivity.kt`).**
  - Added top-level exception handler to `do_GET` in `gui.py`.
  - Added `to-dxf` and `sheet-split` to `KEEP_UNENCRYPTED` in `cli/common.py` so encrypted PDFs don't crash post-conversion.
  - Hardened Watch Folder thread lifecycle (`_run` error recovery, synchronized `stop()`, `data_dir` creation for `watch.lock`, and safe batch retirement preserving merged output if earlier inputs were already retired).
  - Hardened Android Companion `MainActivity.kt`: added `DownloadListener`, strict RFC-1918 LAN check (including `172.16.0.0/12`), HTML-escaped offline error URL, preserved `pendingPdfUri` on offline page, bounded off-UI-thread PDF intent loading, and safe `fileChooserLauncher` error recovery.

## 0.87.2

Book Route Caching, Vision-LLM Default Model Safety & Async Offline AI Model Downloads:

- **Cached CBZ / CBR / EPUB Support Across Secondary Reader Routes (`server/reader_routes.py`, `server/tool_routes.py`).**
  - Unified `_resolve_opened_pdf()` backed by `_get_cbz_open_cached()` so **Manga Lens** (`/api/translate/manga-page`, `/api/translate/manga-page/apply`) and **Vision-LLM OCR** (`/api/ai/vlm-ocr`) work seamlessly on disk-opened `.cbz`, `.cbr`, and `.epub` books without re-converting archives from scratch.
  - Short-circuited `/api/layers` and `/api/scales` to return empty lists for disk-opened `.cbz`/`.cbr`/`.epub` books instead of passing raw archive paths to PDF parsers.
- **Vision-LLM Default Model Safety (`vlm.py`).**
  - Added optional `vlm_model` setting support and prevented Vision-LLM image requests from falling back to the legacy text-only `qwen2.5:7b` default saved by Settings (automatically using `qwen2.5vl:7b` unless a multimodal or explicit model is configured).
- **Async Cancellable Offline AI Model Downloads (`gui.py`, `gui.html`, `static/settings.js`).**
  - Routed `/api/models/download` through `_job_or_now()` and added a live progress bar + Cancel button (`#ai-dl-wrap`) in Settings → Offline AI Models so large ONNX downloads (`PP-OCRv6`, `Baberu OCR`, `LaMa`) report live progress and can be cancelled cleanly.

## 0.87.1

Post-Upgrade Deep Audit & Reliability Pass — fixes across Live Manga Lens, Bookshelf, Chapter Navigation, CBZ/CBR/EPUB, VLM Security, and AI Model RAM Management.

- **Live Manga Lens & Baberu OCR Fixes (`translate/manga.py`, `translate/manga_ai.py`, `translate/pipeline.py`, `static/manga-lens.js`).**
  - Fixed a crash in `translate_manga_page_bubbles()` (replaced non-existent `engines.translate_batch` with `text.translate_texts` + `auto` language detection + `progress.check()`).
  - Eliminated redundant per-bubble SHA-256 disk hashing in `manga_ai.py` (previously hashed 122 MB per bubble ≈ 2.4 GB/page) by checking `_SESSIONS` cache first, and restored the legacy `manga-ocr` directory fallback.
  - Enabled Baberu OCR v1.2 auto-download in `pipeline.py` for Chinese (`zh`) and English (`en`) comics as well as Japanese (`ja`).
  - Fixed `manga-lens.js` `applyToPdf()` so edits stay open on failure/cancel and the success toast only fires on actual apply; added request-sequence race protection, safe error parsing, and `pointercancel` cleanup.
- **Bookshelf Cover Thumbnails, Chapter Navigation & Save-in-Place Protection (`static/tools.js`, `static/reader.js`, `server/reader_routes.py`, `bookshelf.py`).**
  - Fixed Bookshelf cover thumbnails returning HTTP 403 by loading covers via authenticated `api()` fetches with managed `blob:` URLs (and sequence-guarded filter refreshes).
  - Fixed `[` / `]` sibling chapter navigation crashing on non-existent `this.openUrl(...)` → now calls `this.openById(...)`.
  - Protected disk-opened `.cbz`/`.cbr`/`.epub` books from being overwritten with raw PDF bytes on Ctrl+S (`_save_in_place` now rejects non-`.pdf` files and directs users to Save As).
  - Hardened Bookshelf cover extraction (32 MB zip-entry cap, `__MACOSX` filter for EPUB, `ImageOps.exif_transpose`, atomic thumbnail cache writes, normalized `remove_folder`).
- **AI Model RAM Management & VLM Security (`models_manager.py`, `vlm.py`, `i18n.py`, `server/scan_watch_routes.py`).**
  - Added `manga_ai.reset()` and evicted cached ONNX sessions before unlinking files in `models_manager.delete_model()`, `i18n.remove_pack()`, and `/api/translate/unload` ("Free model RAM") — fixing RAM leaks and Windows `PermissionError` on delete; added per-pack download locks.
  - Routed Vision-LLM HTTP calls through `i18n._http_post_json()` to enforce `policy.check_network_allowed()`, HTTPS for remote hosts, redirect safety, and response size caps.
- **CBZ/CBR, EPUB & HTTP Header Hardening (`cbz.py`, `epub.py`, `server/common.py`).**
  - Fixed EPUB `<head><title>` extraction, `%20` URI-encoded paths & `#fragment` stripping, duplicate chapter bookmark collapse, `<svg><image>` covers, `<dc:language>` RTL detection, and XML control-char stripping.
  - Hardened CBZ/CBR zero-copy JPEG passthrough (EOI check, alpha-to-white composite, safe `zf.read`), preserved multi-folder CBR sort order, and caught `subprocess.TimeoutExpired`.
  - Fixed duplicate conflicting `Cache-Control` headers on thumbnail responses and case-insensitive `Content-Encoding` / `Vary` handling in `server/common.py`.

## 0.87.0

Latest 2026 Offline AI Modules & Viewer Refresh: **Baberu OCR v1.2 (JA/ZH/EN Manga OCR)**, **PP-OCRv6 Small & Tiny Standard OCR Tiers**, **TranslateGemma 4B/12B Presets**, and **PDF.js 6.5.438**.

- **Manga AI OCR → Baberu OCR v1.2 (`translate/manga_ai.py`, `translate/manga.py`).**
  - Replaced the legacy 460 MB Japanese-only `manga-ocr` ViT with Apache-2.0 **Baberu OCR v1.2** (122 MB INT4+INT8 ONNX, KV-cached 6-layer GQA decoder) — **3.8× smaller**, faster, higher accuracy on manga dialogue, handwriting & SFX, reads long bubbles up to 256 characters, and natively supports **Japanese, Chinese, and English** in a single checkpoint (with graceful fallback if legacy weights are already cached).
- **Standard / Fast Built-in OCR → PP-OCRv6 Small & Tiny (`ocr/models.py`, `models_manager.py`).**
  - Added **PP-OCRv6 Small** (7.7M, 50 languages, ~16 MB) and **PP-OCRv6 Tiny** (1.5M, ~4 MB, 3.9× faster on CPU than PP-OCRv5 Mobile) to **Settings → Offline AI Models**. Once downloaded, Standard OCR automatically upgrades from PP-OCRv5 to PP-OCRv6 while preserving zero-download offline behavior out of the box.
- **TranslateGemma 4B / 12B & Hunyuan-MT Presets (`vlm.py`, `gui.html`).**
  - Added one-click autocomplete presets (`translategemma:4b`, `translategemma:12b`, `qwen2.5vl:7b`, `qwen2.5:7b`, `hunyuan-mt:7b`) in Settings → Smart AI Translation & Vision-LLM OCR.
- **PDF.js 6.5.438 (`pdfmanager/static/pdfjs/`).**
  - Updated the bundled legacy PDF.js viewer from `6.4.299` to `6.5.438` with Mozilla's latest rendering fixes and performance improvements.

## 0.86.0

Performance & Stability Optimization Pass: **Parallel `pdf_to_cbz` Export**, **Automatic API `gzip` Compression**, and **PDFium Thread-Safety Audit**.

- **Parallel `pdf_to_cbz` Encoding & Per-Page Lock Release (`cbz.py`).**
  - Releases `core.PDFIUM_LOCK` after each page render (properly closing page handles via `pg.close()`) and offloads WebP/JPEG/PNG encoding to a bounded `ThreadPoolExecutor`, speeding up multi-page CBZ exports (~1.6–4× faster) while keeping the Reader and thumbnails responsive.
- **Automatic `gzip` Compression for Large JSON/Text API Responses (`server/common.py`).**
  - Compresses JSON and text API responses ≥ 4 KB when the client advertises `Accept-Encoding: gzip`, cutting bandwidth by ~70–85% over `zpdf --lan` and the Android Companion App.
- **PDFium Concurrency Safety (`bookshelf.py`, `vlm.py`, `translate/manga.py`).**
  - Wrapped all remaining `pdfium.PdfDocument` render paths in `core.PDFIUM_LOCK` to prevent concurrent PDFium crashes when loading multiple Bookshelf cover thumbnails or running Manga Lens / Vision-LLM OCR in parallel.

## 0.85.0

Performance Optimization Pass: **Zero-Copy JPEG CBZ/CBR/Image Opening (~200× faster)**, **O(1) Bookshelf Index**, and **Memory-Bounded Chapter Cache**.

- **Zero-Copy `/DCTDecode` CBZ / CBR / Multi-Image Builder (`cbz.py`).**
  - Replaced ReportLab re-encoding + redundant `PdfReader`/`PdfWriter` double-copy with direct `pypdf` Image XObject embedding: baseline RGB/Grayscale JPEGs pass through zero-copy as `/DCTDecode` (zero pixel decode, zero generation loss, ~200× faster — 40-page JPEG CBZ drops from 4.36s to 0.02s), with automatic `ImageOps.exif_transpose` for rotated phone scans.
- **O(1) Bookshelf ID Index & Folder-Mtime Scan Cache (`bookshelf.py`).**
  - Added a thread-safe in-memory `_ID_INDEX` and folder-mtime scan cache so loading 60+ cover thumbnails and live-filtering the Bookshelf avoid redundant directory scans.
- **Memory-Bounded Multi-Chapter Book Cache (`server/reader_routes.py`).**
  - Expanded `_CBZ_OPEN_CACHE` to 8 entries with a 150 MB total RAM budget so flipping between recent chapters with `[` / `]` stays instant without memory bloat.

## 0.84.0

**Visual Cover-Art Bookshelf** on the Home Screen & **Next/Previous Chapter (`]` / `[`)** Navigation in the Reader.

- **Visual Cover-Art Bookshelf (`bookshelf.py`, `server/reader_routes.py`, `gui.py`, `static/tools.js`, `static/app.css`).**
  - Add local folders of PDFs, `.epub` e-books, and `.cbz`/`.cbr` manga to the Home screen **Bookshelf**, browse by cached JPEG cover thumbnails with format badges (`PDF`/`EPUB`/`CBZ`/`CBR`) and instant live filtering, and click any cover to open directly in the Reader.
- **Next / Previous Chapter Navigation (`bookshelf.py`, `server/reader_routes.py`, `static/reader.js`).**
  - Press `]` or `[` (or use the Command Palette) while reading any book opened from a folder to jump seamlessly to the natural-sorted next or previous chapter/volume in the same folder.

## 0.83.0

Direct **`.epub`**, **`.cbr`**, and **Multi-Image / Folder** Opening in the ZPDF Reader.

- **Direct `.epub` E-Book Reader (`epub.py`, `server/reader_routes.py`, `gui.py`, `static/tabs.js`, `static/reader.js`, `static/tools.js`).**
  - Open `.epub` e-books directly via **File → Open**, drag-and-drop, or the file picker—converted on the fly in pure Python into cleanly typeset PDF pages with clickable chapter outline bookmarks, embedded images, and automatic RTL detection (`page-progression-direction="rtl"`).
- **Direct `.cbr` & Multi-Image Opening (`cbz.py`, `server/reader_routes.py`, `gui.py`, `static/tabs.js`, `static/reader.js`, `static/tools.js`).**
  - Added `.cbr` comic/manga archive support (via `unrar`/`bsdtar`/`7z` or ZIP-renamed `.cbr` auto-detection) and `POST /api/images/open` so dropping one or more PNG/JPG/WebP scans onto the Reader or Home screen opens them directly as a single book.

## 0.82.0

Scanlation Typesetting & Stroked SFX, **Settings → Offline AI Models Manager**, and **Vision-LLM OCR & Visual Translation**.

- **Scanlation-Grade Typesetting & Stroked SFX (`fonts.py`, `translate/manga.py`).**
  - Added comic lettering font discovery (`family="comic"`) for manga speech bubbles while keeping crisp sans-serif for narration captions.
  - Added contrasting stroke halos (`1 Tr` outline + `0 Tr` fill) behind borderless floating SFX/text over complex manga artwork.
- **Settings → Offline AI Models Manager (`models_manager.py`, `gui.py`, `gui.html`, `static/settings.js`).**
  - Added `GET /api/models/status`, `POST /api/models/download`, and `POST /api/models/delete` plus a dedicated **Offline AI models (OCR & Manga AI)** card in Settings to inspect disk usage, pre-download, or remove PP-OCRv6 Medium, RT-DETR v2 Bubble Detector, Japanese Manga-OCR, and LaMa-Manga ONNX weights.
- **Vision-LLM OCR & Visual Page Translation (`vlm.py`, `server/reader_routes.py`, `gui.py`, `privacy.py`).**
  - Added pure-stdlib OpenAI-compatible Vision-LLM client (`POST /api/ai/vlm-ocr`) that sends rendered PDF/CBZ page images to your local VLM (Ollama `qwen2.5vl` / `gemma3` / `llama3.2-vision`, LM Studio) or BYOK endpoint for high-accuracy OCR or direct visual page translation.

## 0.81.0

Manga Reader Superpowers: **True RTL Manga Spreads**, **Live Manga Lens**, and **Interactive Bubble Editor**.

- **True Right-to-Left Manga Spread Mode & Cover Page Offset (`cbz.py`, `static/reader-nav.js`, `static/reader-render.js`, `static/reader.js`, `static/reader.css`).**
  - Auto-detects RTL manga from `ComicInfo.xml` (`<Manga>YesAndRightToLeft</Manga>`) when opening `.cbz` archives and from PDF `/ViewerPreferences /Direction /R2L`.
  - Adds **Right-to-left manga reading** (reversed two-page spread order + flipped `←`/`→` page keys) and **Cover page alone (align spreads)** (`SpreadMode.EVEN` vs `ODD`) to the Reader View menu and Command Palette.
- **Live "Translate This Page" Manga Lens & Interactive Bubble Editor (`translate/manga.py`, `server/tool_routes.py`, `static/manga-lens.js`, `static/reader.js`, `static/reader.css`).**
  - Press `Shift+T` (or open **Manga Lens** from the menu/Command Palette) to detect, OCR, and translate speech bubbles on the current page only, rendered as interactive overlays directly over the artwork.
  - Hold `Space` (or click **Original**) to peek at the original art underneath.
  - Click any bubble overlay to edit its text inline, adjust font size (`A-`/`A+`), drag to move, resize, or remove, then click **Apply to PDF** to burn the edited bubbles into the page with full Undo/Redo support.

## 0.80.1

Open `.cbz` Comic & Manga Archives Directly in the ZPDF Reader.

- **Direct `.cbz` Reader Support (`server/reader_routes.py`, `gui.py`, `static/reader.js`, `static/tabs.js`, `static/tools.js`).**
  - Open `.cbz` archives directly via **File → Open**, drag-and-drop onto the
    Reader or Home screen, or the file picker—converted on the fly into a
    readable, annotatable, translatable PDF (with HTTP Range streaming and
    in-memory caching for files opened from disk).

## 0.80.0

Optional **Manga AI Pack** (ONNX Neural Bubble & Borderless Text Detector, Japanese `manga-ocr`, LaMa-Manga Neural Inpainting, and Page-Context LLM Manga Script Translation).

- **Neural Bubble & Borderless Text Detector (`translate/manga_ai.py`, `translate/manga.py`).**
  - Added on-demand Apache-2.0 RT-DETR v2 ONNX detector (`ogkalu/comic-text-and-bubble-detector`,
    `detector-v4-s_int8.onnx`, ~11 MB) to detect speech bubbles, jagged shout
    bubbles, and borderless floating text over screentones/artwork, with
    automatic fallback to the built-in CV detector when offline.
- **Japanese `manga-ocr` ONNX (`translate/manga_ai.py`, `translate/manga.py`).**
  - Added pure-ONNX ViT encoder-decoder support for `mayocream/manga-ocr-onnx`
    (Apache-2.0, zero PyTorch) to read stylized manga fonts, vertical text with
    furigana, and handwritten dialogue crops on Japanese manga.
- **LaMa-Manga Neural Inpainting (`translate/manga_ai.py`, `translate/manga.py`).**
  - Added INT8 `LaMa-Manga` ONNX inpainting (`Liiesl/lama-manga-onnx-quant`,
    ~60 MB, Apache-2.0) triggered selectively on borderless text and high-variance
    screentone/artwork backgrounds, while keeping instant flat/feathered fills
    for clean white/black bubbles.
- **Page-Context LLM Manga Script Mode (`translate/engines.py`, `translate/manga_ai.py`, `translate/pipeline.py`).**
  - Added a dedicated manga/comic dialogue system prompt and page-by-page script
    translation with trailing cross-page context when using a local or BYOK LLM,
    plus an **Enhanced Manga AI** checkbox in the Translate PDF tool.

## 0.79.0

Upgrade Built-in OCR Best Accuracy to **PP-OCRv6 Medium** (~5.2× faster on CPU & +5% higher accuracy).

- **PP-OCRv6 Medium Best-Accuracy Models (`ocr/models.py`).**
  - Upgraded Best-accuracy built-in OCR from `PP-OCRv5_server` (~173 MB) to
    **`PP-OCRv6_medium`** (`PP-OCRv6_det_medium.onnx` + `PP-OCRv6_rec_medium.onnx`,
    ~139 MB total, ~5.2× faster end-to-end on CPU, +4.6% detection Hmean and
    +5.1% recognition accuracy, covering 50 languages in one model).
  - Stored PP-OCRv6 medium weights separately (`best_v6_det.onnx` /
    `best_v6_rec.onnx`) so cached PP-OCRv5 files never conflict, with automatic
    fallback to PP-OCRv5 Server on older `rapidocr` installs and PP-OCRv5
    script-specific recognizers for non-Latin/non-CJK scripts.

## 0.78.1

Fix Built-in OCR Best-Accuracy Stalls & Add Live Model Download Progress.

- **Built-in OCR Best-Accuracy Performance & Stability (`ocr/runner.py`, `ocr/preprocess.py`, `ocr/models.py`, `ocrtables.py`).**
  - Fixed Best-accuracy mode stalling or appearing to hang on multi-page scans:
    - Capped parallel worker processes for PP-OCRv5 server models to at most 2
      (with an 1800 MB per-worker RAM budget) and bounded ONNX Runtime
      `intra_op_num_threads` / `inter_op_num_threads` per worker to prevent CPU
      thread oversubscription and RAM swap thrashing.
    - Used the fast standard model for 0°/90°/180°/270° page orientation
      detection instead of running the heavy server detector 3 extra times.
    - Capped per-page server-model low-confidence line retries (8 worst lines)
      and table cell re-reads (16 cells), skipping redundant second-pass server
      detector calls when text was already recognised.
    - Added live MB / percentage download progress and immediate Cancel support
      when fetching the ~80 MB Best-accuracy models, plus responsive 0.5 s
      cancellation polling in the worker pool.

## 0.78.0

Direct Android Companion APK Release Packaging (`ZPDF-<version>-android.apk` + SHA-256).

- **Automated Android APK Release Pipeline (`.github/workflows/build-app.yml`).**
  - Added a dedicated `android-apk` CI & release job (JDK 17 + Gradle 8.11.1 +
    Android SDK 35) that compiles `mobile/android/`, packages
    `ZPDF-<version>-android.apk` and `ZPDF-<version>-android.apk.sha256`, and
    publishes them directly alongside Windows, macOS, and Linux downloads on
    `Tempura-446/ZPDF-releases`.
- **Direct Android APK Download Links (`packaging/release.py`).**
  - Added direct Android APK download instructions to every release's install
    notes and the `ZPDF-releases` landing page.
- **Make-It-Fillable Underline Text Alignment (`formdetect.py`).**
  - Aligned detected single-line underline text fields vertically with adjacent
    same-row labels (and extended the bottom slightly past the line stroke for
    descenders) instead of placing a tall 19 pt box strictly above the line, so
    typed text sits cleanly on the underline and lines up with the rest of the
    row.

## 0.77.0

OCR, Translation & Manga Formatting v5 + Android Companion App Phase 2.

- **OCR, Translation & Manga v5 (`ocr/layout.py`, `translate/text.py`, `translate/manga.py`).**
  - OCR now drops hallucinated repeated-symbol border/ruler lines (`||||||||`,
    `========`, `--------`) inside `_lines()` so table borders and scan edges
    never pollute search or translation.
  - Translation now protects URLs, reference codes, emails, and user glossary
    terms with sentinels on the **LLM path** as well as offline neural MT, and
    automatically chunks overlong sentences (>450 chars) with
    `_split_long_for_mt` so 512-token neural models never truncate tails.
  - Manga formatting adds optional **Comic ALL-CAPS** lettering (`comic_caps=True`
    / `_to_comic_caps()`) and distinct upright regular typography for rectangular
    narration/caption boxes.
- **Android & Mobile Companion App Phase 2 (`gui.py`, `server/common.py`, `mobile-touch.js`, `mobile/android/`).**
  - Added opt-in **LAN Companion Mode** (`make_server(..., lan=True)`) with
    strict RFC-1918 / `.local` host validation (`_is_lan_host`) and
    `GET /api/companion/info` pairing metadata (default remains strictly
    `127.0.0.1`-only).
  - Upgraded the floating mobile bottom dock (`mobile-touch.js`) with an
    **LTR / RTL Manga swipe-direction toggle** and 1-tap **Local AI Assistant**
    shortcut, plus `window.zpdfOpenBase64Pdf` Android intent bridge.
  - Upgraded Android `MainActivity.kt` with incoming `ACTION_VIEW` PDF intent
    handoff into the Reader and a clean native offline reconnect screen with
    `ZpdfAndroid.openSettings()` / `retryConnection()` bridge.

## 0.76.0

OCR, Translation & Manga Formatting v4 (Adaptive Binarization Retry, Full-Page Vertical CJK RTL Order, WCAG Contrast, Sentence-Aware Chunking & Broken-Outline Manga Recovery).

- **OCR v4 (`pdfmanager/ocr/preprocess.py`, `pdfmanager/ocr/layout.py`).**
  - Added local-mean adaptive binarization fallback (`_adaptive_binarize_crop`)
    inside `_retry_low_confidence()` to recover faint/shaded ink on uneven
    scans.
  - Added full-page vertical CJK (*tategaki*) RTL column reading order in
    `_ordered()` so scanned Japanese books and manga extract right-to-left,
    top-to-bottom.
  - Added soft-hyphen (`\u00ad`) cleanup and optional line-wrap de-hyphenation
    in `text_of(lines, dehyphenate=True)`.
- **Translation v4 (`pdfmanager/translate/text.py`, `layout.py`).**
  - Added sentence-aware long-paragraph chunking (`_split_long_for_mt`) so
    512-token neural MT models never truncate long paragraphs.
  - Upgraded overlay text contrast selection to WCAG 2.1 linearized relative
    luminance (`_contrast_ratio < 4.5`) for crisp legibility on tinted boxes.
- **Manga Formatting v4 (`pdfmanager/translate/manga.py`).**
  - Added 1px morphological closing before bubble CCL to recover hand-drawn
    speech bubbles with tiny 1–2px ink outline gaps.
  - Upgraded `order_manga_bubbles()` with panel/gutter-aware XY-cut RTL/LTR
    ordering for 2-column and 4-koma manga pages.

## 0.75.0

OCR, Translation & Manga Formatting Power Upgrade.

- **Strengthened OCR (`pdfmanager/ocr/preprocess.py`, `pdfmanager/ocr/layout.py`).**
  - Border-safe paper/contrast measurement ignores outer 4% black scan margins
    so scanner borders no longer skew background flattening.
  - Low-confidence line retries now apply `UnsharpMask` after 2× upscaling on
    small/blurry text and automatically attempt an inverted-polarity pass on
    dark-background crops (white text on dark headers/banners).
  - CJK-aware `_prose()` enables clean multi-column CJK splitting; upright
    vertical CJK (*tategaki*) pages are no longer misclassified as rotated
    sideways pages in `_reads_wrong_way()`.
  - Post-OCR normalization expands Latin ligatures (`ﬁ/ﬂ/ﬀ/ﬃ/ﬄ`), strips stray
    control characters, and drops isolated 1-char low-confidence punctuation
    speckles.
- **Improved Translation (`pdfmanager/translate/text.py`, `layout.py`).**
  - Hardened neural entity protection for inline `` `code` ``, semantic
    versions (`v1.2.3`), `snake_case` identifiers, and ISO currency amounts
    (`USD`/`EUR`/`GBP`/`JPY`/`￥`), with fullwidth-digit and separator-tolerant
    sentinel restoration.
  - Added column-aware reading-order sorting (`_sort_blocks_reading_order`),
    Unicode de-hyphenation (`-`, `\u00ad`, `\u2010`, `\u2011`), zero-space
    CJK-to-CJK line joining, bold subheading separation, trimmed border-safe
    background color sampling, and progressive line-leading tightening
    (`1.20 → 1.08`) before clipping dense cells.
- **Improved Manga Formatting (`pdfmanager/translate/manga.py`, `pdfmanager/cbz.py`).**
  - Raster bubble OCR now strips narrow furigana/ruby columns and sorts
    vertical Japanese columns right-to-left (`_order_and_clean_bubble_lines`).
  - Added elliptical/diamond-shaped comic dialogue wrapping
    (`_wrap_elliptical`) for oval bubbles, comic punctuation & emphasis polish
    (`_format_comic_text`: `…`, `—`, `?!`, bold shouts up to 22pt via binary
    search, italic whispers/thoughts), Gaussian-feathered bubble erasing masks,
    and adaptive paper-luminance bubble detection.
  - `cbz_to_pdf` preserves monochrome/grayscale manga pages losslessly
    (`FlateDecode` PNG) instead of lossy JPEG so fine kanji strokes &
    screentones stay crisp for OCR.

## 0.74.0

Local AI Document Assistant (Ask this PDF with Clickable Page Citations, Document/Chapter Summarizer & Structured Table/Key-Value Extractor).

- **Local AI Document Assistant Engine (`pdfmanager/assistant.py`).**
  - Reuses the user's configured Ollama / LM Studio / OpenAI-compatible
    endpoint from Settings (`translate_api_url`, `translate_model`,
    `translate_api_key`) and routes all requests exclusively through
    `i18n._http_post_json` (loopback-HTTP allowed, HTTPS-only remote, redirect
    sanitization, and enterprise network policy enforcement).
  - **Ask this PDF (`POST /api/ai/ask`)**: lightweight local lexical page
    ranking fits large PDFs into local 7B model context windows and extracts
    inline `[p. N]` citations.
  - **Document / Chapter Summarizer (`POST /api/ai/summarize`)**: summarizes
    full PDFs or custom page ranges in Key Bullets, Executive, or Study Notes
    styles with page citations.
  - **Structured Table & Key-Value Extraction (`POST /api/ai/extract`)**:
    extracts invoices, forms, and tables to clean JSON and CSV.
- **Reader UI (`static/ai-assistant.js`).**
  - Added Local AI Assistant modal to the Reader More menu and Command Palette
    with **clickable `[p. N]` page citation chips** and one-click **Copy /
    Download JSON / Download CSV** export buttons.

## 0.73.0

Android Companion App (Phase 1 Foundation) — Installable PWA Shell, Touch-First Mobile Reader & Kotlin WebView Project.

- **Installable PWA & Offline UI Shell (`manifest.webmanifest`, `icon.svg`, `sw.js`).**
  - Added `.webmanifest` MIME type (`application/manifest+json`) and pre-token
    routes for `/manifest.webmanifest` and `/sw.js` in `pdfmanager/gui.py`.
  - `sw.js` caches static UI shell assets (`/static/*`) while strictly
    bypassing all `/api/*` private document endpoints.
- **Touch-First Mobile Reader & Translator Shell (`static/mobile-touch.js` + `reader.css`).**
  - Added swipe-left / swipe-right page turns (respecting horizontal scroll
    when zoomed in), double-tap zoom toggle (`page-width` ↔ `150%`), and a
    44px-target floating mobile bottom dock (Prev / Page / Next / Reading Theme
    cycle / Translate page) on narrow and coarse-pointer screens.
- **Android Companion Kotlin WebView Scaffold (`mobile/android/`).**
  - Added ready-to-build Gradle/Kotlin Android project (`MainActivity.kt`,
    `AndroidManifest.xml` with `application/pdf` `ACTION_VIEW` intent filter,
    native file chooser, hardware back navigation, and saved companion URL
    preference).

## 0.72.0

Reader Comfort & Power-User Upgrade (Smart Night/Sepia/E-Ink Themes, Workspace Sessions & In-Place OCR Typo Editor).

- **Smart Reading Themes (Smart Night, Warm Sepia, E-Ink High Contrast).**
  - Upgraded the Reader page display from a single dark toggle to four
    persistent reading themes (`light`, `night`, `sepia`, `eink`) synced across
    primary and split-view panes, accessible from the Reader More menu and
    Command Palette.
- **Workspace Sessions (`pdfmanager/sessions.py`).**
  - Save, restore, and delete named multi-tab workspace snapshots including open
    documents, active tab, per-tab reading positions/zoom/rotation, and
    split-view layout/sync settings via `GET/POST /api/sessions` and
    `POST /api/sessions/delete`.
  - Respects ZPDF's privacy settings and strict `OpenFiles` filesystem
    sandboxing (never accepts arbitrary paths from the browser).
- **In-Place OCR Typo Editor (`pdfmanager/textlayer.py` + `checkocr.js`).**
  - Added `read_all_ocr_words` (`POST /api/ocr/words`) and **All words** mode
    in Check OCR so users can click and fix *any* invisible OCR word—even
    high-confidence ones—without touching page pixels.
  - Added `replace_ocr_text` (`POST /api/ocr/replace`) and inline **Find &
    Replace** across the invisible OCR text layer with proportional `Tm`
    horizontal scaling and full undo/redo integration.

## 0.71.0

Book & Manga Publishing Studio (CBZ Archives, RTL/Signature Booklet Imposition & Spine Calculator).

- **CBZ Comic & Manga Archive Engine (`pdfmanager/cbz.py`).**
  - `cbz_to_pdf`: natural-sorted image extraction (`page_2.png` before
    `page_10.png`), zip-slip path-traversal & decompression-bomb guards, and
    optional `/ViewerPreferences << /Direction /R2L >>` for right-to-left manga
    reading.
  - `pdf_to_cbz`: exports PDFs to `.cbz` archives (WebP, JPEG, or PNG pages)
    with `ComicInfo.xml` metadata and `core.render_scale` OOM protection.
  - `translate_cbz`: one-shot `.cbz` → Manga v2 speech-bubble translation →
    `.cbz` or `.pdf` pipeline.
  - Exposed in CLI (`zpdf cbz-to-pdf`, `zpdf pdf-to-cbz`) and GUI Convert tools
    (**PDF → CBZ (Comic/Manga)**).
- **Booklet Imposition v2 (`core.booklet`) & Print-on-Demand Spine Calculator (`core.spine_width_mm`).**
  - Added **Right-to-Left (Manga / Japanese)** binding alongside Western LTR
    saddle-stitch (`--binding ltr|rtl`), **multi-signature sections**
    (`--signature 8|16|32`), and **creep compensation** (`--creep` mm) in both
    CLI and the GUI **Booklet** tool.
  - Added `core.spine_width_mm` and `zpdf spine` with commercial & POD paper
    stock presets (`manga_60gsm`, `uncoated_80gsm`, `white_90gsm`,
    `cream_90gsm`, `gloss_115gsm`, `matte_130gsm`) and full-wrap cover
    dimensions.

## 0.70.0

Print-Production CMYK Preflight v3 (Press-Room Grade).

- **Recursive Form XObject (`/Subtype /Form`) Inspection & Separation (`pdfmanager/preflight.py`).**
  - Preflight checks, pure-Python fixes, and C/M/Y/K plate separation now
    recursively traverse nested Form XObjects (with CTM composition, Form-local
    `/Resources`, and cycle guards), catching low-DPI images, >300% TAC fills,
    RGB logos, hairlines, and white overprint inside placed artwork from
    InDesign, Illustrator, Figma, and Canva.
- **Pure-Python One-Click CMYK Press Fixes (Zero Ghostscript Required).**
  - `fix_rich_black_text=True`: converts small rich-black body text (`<= 12 pt`)
    to crisp pure 100% K (`0/0/0/1 k`) with `/op true` overprint.
  - `clamp_tac`: GCR-preserving ink-limit clamping on both CMYK vectors and
    embedded CMYK `Image` XObjects so every pixel/fill stays under your paper
    stock's TAC limit (280% / 300% / 320%).
  - `fix_hairlines`: bumps sub-threshold hairline strokes (`< 0.25 pt`) up to
    `0.25 pt`.
  - `convert_rgb_to_cmyk=True`: converts `DeviceRGB` vectors and Image XObjects
    to `DeviceCMYK` directly in Python.
- **Spot Ink Inventory & Registration-Colour Hazard Audit.**
  - Reports all named `Separation` / `DeviceN` spot inks (`spot_colors`), warns
    on >2 spot inks (`many_spot_colors`), and flags `/Separation /All` (400%
    registration ink) accidentally used inside the page (`registration_color`).
- **Live Ink-Density Eyedropper & "Fix All CMYK Press Issues" (`POST /api/preflight/inkmap`, `reader.js`).**
  - Hover over the Reader's Output Preview to read live **`C% · M% · Y% · K%`
    and `TAC%`** under your cursor, and apply all pure-Python CMYK press fixes
    in one click.

## 0.69.0

Print-Production CMYK Preflight v2 & Output Preview Suite.

- **PDF/X-1a & PDF/X-4 Compliance Profiles (`pdfmanager/preflight.py`).**
  - Added `--profile standard|pdfx-1a|pdfx-4` checking ISO 15930 rules:
    `GTS_PDFX` `/OutputIntents` characterization profile, `/Info /Trapped`
    status (`/True` or `/False`), `/TrimBox` or `/ArtBox` exclusivity,
    encryption and JavaScript prohibitions, RGB colour errors, and live
    transparency rules (`error` in PDF/X-1a, permitted in PDF/X-4).
- **Overprint, Knockout & Total Ink Coverage (TAC) Audit.**
  - Tracks `/ExtGState` `/OP` and `/op` across graphics states to flag critical
    **white overprint** errors (`white_overprint` — white text/vectors that
    would vanish on press) and pure-black small text knockouts
    (`black_knockout_text`).
  - Measures **Total Ink / Area Coverage (`max_tac`, default 300%)** across both
    CMYK vector fills/strokes and embedded CMYK `Image` XObjects (`high_tac`).
- **True CMYK Plate Separation & TAC Heatmap Output Preview (`/api/preflight/preview`, `reader.js`).**
  - Separates real PDF `DeviceCMYK`, `DeviceGray` (K-only), and `DeviceRGB`
    (GCR) operators and Image XObjects into individual **Cyan**, **Magenta**,
    **Yellow**, and **Black (K)** plates plus a quantitative **TAC Heatmap**
    highlighting warning and over-limit ink zones right inside the Reader's
    Print Preflight dialog.
- **One-Click Press Fixes (`preflight.fix`).**
  - Added **Fix white overprint** (`fix_white_overprint=True`) and **Add PDF/X
    OutputIntent** (`add_pdfx_intent=True`, setting `GTS_PDFX` `CGATS TR 001`,
    `/Trapped /False`, and `/TrimBox`).
- **Security Hardening.** Enforced `https://`-only URLs in OCR model downloads
  and `core.render_scale` giant-page OOM protection in Manga mode.

## 0.68.0

Manga / Comic Speech-Bubble Mode v2.

- **Shape-Aware Interior Cleaning & Pixel-Accurate Masks (`pdfmanager/translate/manga.py`).**
  - Automatically classifies detected bubbles into rectangular narration boxes
    (`rect` → inset rounded-rect), standard speech bubbles (`oval` → inset
    ellipse), and irregular/spiky shout bursts (`polygon` → hole-filled,
    inward-eroded RGBA mask patch) so the artist's borders and surrounding
    artwork stay completely intact.
- **Dark / Inverted Speech Bubbles (`inverted=True`).**
  - Detects dramatic dark/black bubbles with white text alongside standard light
    bubbles, cleaning with the sampled dark interior color and typesetting
    translated dialogue in crisp white.
- **Digital Manga Zero-OCR Fast Path (`extract_digital_bubble_text`).**
  - When a manga or comic PDF already contains selectable glyphs inside a
    bubble, extracts them directly (with vertical CJK RTL column ordering and
    furigana stripping) without running OCR.
- **OCR Pre-Processing & Comic Lettering Polish.**
  - Added `preprocess_bubble_for_ocr` (auto-inversion for dark bubbles, 2×
    LANCZOS upscaling for small crops, autocontrast, and white margin padding).
  - Added automatic reading direction (`default_reading_dir`: RTL for
    Japanese/Chinese/Korean manga, LTR for Western comics) and balanced
    multi-line comic wrapping (`_wrap_balanced`) to eliminate single-word orphan
    lines inside bubbles.

## 0.67.0

Vertical CJK (*Tategaki*) Book Translation & Manga / Comic Speech-Bubble Mode.

- **Vertical CJK (*Tategaki*) Support (`pdfmanager/translate/vertical.py`).**
  - Automatic page-level detection of vertical Japanese and Traditional/Simplified
    Chinese layouts (`is_vertical_cjk_page`) across all translation modes
    (`side-by-side`, `bilingual-pages`, `bilingual`, `in-place`, `text`).
  - Automatic furigana / ruby annotation stripping (`size <= 0.62 × body_size`),
    Unicode vertical presentation punctuation normalization (`﹁﹂﹃﹄︵︶︱` →
    `「」『』（）—`), top-to-bottom column grouping, and right-to-left paragraph
    merging so novels and light novels translate cleanly without cross-column
    scrambling.
- **Manga / Comic Speech-Bubble Translation Mode (`mode="manga"`, `pdfmanager/translate/manga.py`).**
  - 100% offline, commercial-safe pure Python + NumPy + Pillow + ReportLab
    connected-component speech-bubble detector (`detect_speech_bubbles`) that
    filters out page margins and empty panels, orders bubbles in manga reading
    order (top-to-bottom bands, right-to-left within each band), extracts bubble
    dialogue, cleans strictly inside each bubble's inset ellipse (preserving the
    artist's black outline and surrounding artwork), and typesets centered,
    auto-fitted dialogue inside each bubble.
  - Available in the Translate tool UI (**Manga / Comic (speech bubbles)**) and
    CLI (`zpdf translate --mode manga`).

## 0.66.0

Interactive Reader Diff Viewer, Live Bilingual Book Reading, Attachments GUI, Keyboard Crop/Redaction & Batch Hardening.

- **Interactive Side-by-Side Diff Viewer in Reader Split View.** Added
  `POST /api/reader/compare` (supporting both opened `fileId`s and uploads) and
  a **Highlight diff** mode in Split View with red/green change overlays,
  aligned page syncing (`row.old <-> row.new`), and Prev/Next change navigation.
- **Book & Reading Experience Suite.**
  - **Live bilingual split-view reading (`__translate__`)**: read the original
    PDF on the left with a live, cached translated pane on the right as you flip
    pages (`From`/`To` selectors, `dir="auto"` RTL, Original/Translated toggle).
  - **Preserved & remapped bookmarks in `bilingual-pages`**: chapter outlines
    are now cloned, remapped to the interleaved page numbers, and translated.
  - **Persistent reading progress**: tracks `maxPage`, `totalPages`, and
    percentage per document fingerprint in `reader-render.js` / `reader-nav.js`.
- **Embedded Attachments GUI + Keyboard Crop & Redaction.**
  - Added `POST /api/attachments/update` and **Attach file… / Remove** controls
    in Reader Document Properties with full Undo/Redo + Save support.
  - Added Arrow-key nudge (`1 pt`, `Shift` = `10 pt`), `Alt+Arrow` resize,
    `Enter` apply, `Delete` remove, and `Escape` cancel to Reader visual crop
    (`cropmode.js`), redaction marks (`annotate.js`), and `RegionEditor`
    (`regions.js`).
- **Multiprocessing `core.batch_run` & Docs Refresh.** Added explicit
  `mode="thread" | "process"` support and `BrokenProcessPool` hardening to
  `core.batch_run`, and refreshed `docs/RELEASE_READINESS.md` for `v0.66.0`.

## 0.65.0

Backend Modularization (Wave 2) & diagnostic error-handling hardening.

- **Modularized all six remaining >2,000-LOC backend monoliths (~14,500 LOC)
  into cohesive, domain-focused subpackages** with 100% public API compatibility:
  - `pdfmanager/accessibility/` (`geometry`, `scanner`, `layout`, `tagger`, `checker`)
  - `pdfmanager/server/operations/` (`_deps`, `catalog`, `dispatch`, `repair`, `runner`, `preview`)
  - `pdfmanager/cli/` (`common`, `commands_edit`, `commands_convert`, `commands_multi`, `parser`)
  - `pdfmanager/translate/` (`models`, `engines`, `text`, `layout`, `pipeline`)
  - `pdfmanager/core/` (`io`, `geometry`, `pages`, `security`, `stamp`, `convert`)
  - `pdfmanager/ocr/` (`_facade`, `engines`, `models`, `preprocess`, `layout`, `runner`)
- **Replaced all 44 silent `except Exception: pass` sites across `pdfmanager/`**
  with scrubbed `zpdf` (`applog`) debug diagnostics and added a permanent
  AST regression guard in `tests/test_code_quality.py`.
- **Extended `tests/test_imports.py`** to verify independent importability and
  two-way dependency guards across both top-level `.py` modules and subpackages.

## 0.64.4

Book-focused bilingual translation + Reader & Translate PDF UI/UX and batching optimizations.

- **New `bilingual-pages` mode (Bilingual book).** Outputs alternating Original
  Page N → Translated Page N at normal single-page book width, preserving covers,
  illustrations, diagrams, charts, tables, and formatting; pure-image covers and
  full-page illustrations are emitted once without duplication.
- **Book-optimized `bilingual` (stacked paragraph reflow).** Preserves pure-image
  covers and full-page illustrations verbatim instead of replacing them with a
  placeholder, detects and strips repetitive running headers/footers and
  standalone page numbers in the top/bottom 9% margin bands, and upgrades
  typography with chapter heading hierarchy, a left accent bar for translations,
  and a quiet `Original p. N` footer.
- **Faster book translation & zero-upload Reader quick-translate.** Increased
  outer neural batch size to 128 in `translate_texts()` for better CTranslate2
  length-sorted bucketing across pages, and switched Reader's
  `translateCurrentPage()` to reference open unmodified PDFs by `fileId` instead
  of re-uploading the entire PDF blob over HTTP.
- **Translation UI & UX polish.** Moved `English` to the top of the `To language`
  selector, shortened layout dropdown labels with a book-focused hint, fixed
  1-click pack recovery for MADLAD-only languages (`madlad-400-3b`), removed the
  duplicate language list in `reader.js`, and upgraded Reader quick-translate
  with persisted languages, `⇄ Swap`, `dir="auto"` RTL support, a
  `Translated / Original` toggle, and a `Next page →` reading flow.

## 0.64.3

Performance & memory release: ~4× faster cold startup, 2–3× faster offline MADLAD-400 translation, warm OCR batch pool, gzipped static assets, and 1-click model RAM release.

- **~4× faster cold startup.** Extracted zero-dependency `pdfmanager/errors.py`
  (`PdfManagerError`) and deferred `pypdf`, `cryptography`, `PIL`, and `core`
  imports across `gui.py` and `server/*` so the desktop window and HTTP server
  launch in ~160 ms before any PDF/crypto libraries load.
- **2–3× faster offline MADLAD-400 translation & instant Cancel.** Added
  per-batch string deduplication (headers/footers/table headings translated
  once), length-sorted token-bounded sub-batching (`max_batch_size=2048,
  batch_type="tokens"`, 32 chunks/sub-batch with mid-batch `progress.check()`),
  `beam_size=2` for multi-billion MADLAD-400 models, and `inter_threads=2` on
  6+ core CPUs.
- **Free model RAM button.** Added `POST /api/translate/unload` and a **Free
  model RAM** button in **Settings → Language** to release cached CTranslate2
  translators from memory on demand without restarting ZPDF.
- **Warm OCR worker pool for batch jobs.** Reuses a bounded
  `ProcessPoolExecutor` across consecutive OCR files with a 120 s idle TTL and
  `atexit` cleanup so batch folder OCR avoids re-spawning ONNX workers per file.
- **Pre-cached gzip static asset serving.** Automatically serves gzip-compressed
  JS/CSS/SVG/JSON assets (>4 KB) from `_STATIC_CACHE` when the browser sends
  `Accept-Encoding: gzip`, cutting initial reader payload by ~75%.

## 0.64.2

Fixed pack removal confirmation dialog and redesigned Settings with clean section tabs.

- **Fixed Remove language pack / Clear history / Starter rules confirmation.**
  `appAsk()` in `app-core.js` previously only accepted positional arguments
  `(title, text, buttons)`, causing object-style confirmation calls in
  `settings.js` and `watch-ui.js` to throw before the removal API call ever ran.
  `appAsk()` now supports both signatures cleanly, with danger-styled confirm
  buttons and proper error feedback.
- **Redesigned Settings dialog.** Organized Settings into 5 focused tabs
  (**General**, **Language**, **Automation**, **Privacy**, **About**) with
  keyboard arrow-key navigation, grouped surface cards, collapsible secondary
  forms (Add watched folder, Developer GitHub repo/token), and polished
  installed-pack cards with a **Retired · safe to remove** badge for legacy
  `nllb-200-*` packs.

## 0.64.1

Translation pack cleanup & expanded MADLAD-400 language options.

- **Removable legacy language packs.** Fixed `remove_pack()` in `i18n.py` so
  previously downloaded retired packs (such as `nllb-200-1.3b` and
  `nllb-200-3.3b`) can be cleanly removed from **Settings → Language** while
  keeping strict path-traversal protection.
- **94 languages in Translate PDF & Reader.** Expanded the **From language**
  and **To language** dropdowns in both **Translate PDF** (including the Reader
  File Panel) and Reader's **Translate this page…** dialog (plus MADLAD-400
  code mappings in `translate.py`) from 18 to 94 major world languages, with
  **Auto-detect** enabled by default in Reader page translation.

## 0.64.0

Speed, Polish & Full Coverage: faster startup, virtualized large-PDF page board, OCR worker caching, Smart Filing Rules editor, full i18n/ARIA polish, and complete HTTP route test coverage.

- **Faster startup & large-PDF performance.** Lazy-imported heavy backend
  modules (`numpy`/`search`, `pikepdf`/`layers`, `ocr`, `accessibility`,
  `certsign`, `compare`, `redact`, `preflight`, `office`) in `gui.py` and
  `server/*`; cached `PdfDocument` handles per OCR worker process instead of
  re-parsing the PDF on every page; and virtualized the `pages.js` page-picker
  grid for 120+ page PDFs with windowed row rendering and overscan.
- **Full i18n catalog & UI/accessibility polish.** Expanded `data-i18n`
  attributes across navigation, tool cards, Settings, Translate, and dialogs
  with 100% key parity across all 5 locales (`en`, `es`, `fr`, `de`,
  `zh-Hans`); added a Smart Filing Rules viewer/editor (add, edit, reorder,
  delete) in Settings; added shared arrow-key navigation across Reader
  `role="menu"` popups and `role="tablist"` strips; added 1-click missing-pack
  download recovery in the Reader File Panel; and matched desktop window
  startup background color (`#0f1114` / `#f6f6f3`) to OS dark mode.
- **Full HTTP route coverage & bug fixes.** Added live HTTP integration tests
  for all `/api/form/*`, `/api/recent/restore`, `/api/comments/markdown`,
  `/api/quantities`, `/api/password/strength`, and `/api/filing/*` endpoints,
  fixing a missing `_safe_name` import in `POST /api/form/import` and filename
  glob / response parsing in `POST /api/filing/preview`.

## 0.63.2

100% commercial-safe offline translation stack: Google MADLAD-400 (3B / 7B / 10.7B, Apache-2.0) and optional Helsinki-NLP OPUS-MT fast pairs.

- **Replaced Meta NLLB-200 (`CC-BY-NC-4.0`) with Google MADLAD-400 (`Apache-2.0`).**
  Added all three CTranslate2 `int8` universal tiers covering 400+ languages
  directly: **MADLAD-400 3B** (2.96 GB, fast, 8+ GB RAM), **MADLAD-400 7B**
  (8.32 GB, back-translated, 16+ GB RAM), and **MADLAD-400 10.7B** (10.74 GB,
  flagship offline quality, 24+ GB RAM / GPU), automatically preferring the
  highest installed tier (`10.7B > 7B > 3B`).
- **Optional Helsinki-NLP OPUS-MT fast pairs (`CC-BY-4.0 / Apache-2.0`).**
  Added lightweight bidirectional pairs (`opus-es`, `opus-fr`, `opus-de`,
  ~312 MB each) for fast CPU translation on lower-RAM machines.
- **License notices.** Added third-party attributions for Google MADLAD-400,
  Helsinki-NLP OPUS-MT, and Argos Translate (`MIT / CC0`) in **Settings → About**
  and `THIRD-PARTY-NOTICES.txt`.

## 0.63.1

Post-release audit hardening: broken API endpoint fixes, security & SSRF/checksum guards, major OCR/translation memory reductions, and UI/UX/i18n fixes.

- **Critical API & translation fixes.** Fixed `POST /api/preflight/fix`,
  `GET /api/audit`, and `GET /api/policy` (`AttributeError` / top-level `do_GET`
  error handling); preserved non-text image/diagram pages in `translate_pdf`
  `in-place` mode; propagated `progress.Cancelled` during OCR/layout/LLM/CT2
  translation; scoped annotation translation to selected `pages`; and added
  `ctranslate2|sentencepiece` to the self-updater's `_NO_BUILD` fallback regex.
- **Security & privacy hardening.** Enforced `policy.check_network_allowed()`
  and IP/DNS-level SSRF checks in Web-to-PDF (blocking local paths in URL mode),
  prevented stored AI API key fallback when `/api/translate/test` overrides the
  endpoint URL, made curated language-pack SHA-256 verification fail-closed with
  safe 3xx redirect validation and zip-bomb/symlink extraction guards, sanitized
  `target_lang` and `_form_import` filenames, and blocked metadata hosts in eSCL.
- **Performance & memory ceilings.** Eliminated 2–5 GB PIL bitmap retention in
  OCR Pass 1 (72-DPI preview hashing + on-demand full-DPI rendering), capped
  `_CT2_CACHE` with a 4 GB byte budget + single-flight loading lock and bounded
  `_SubwordBpe._cache` / `ocr._engines`, released upload buffers before running
  async jobs, cached `make_safe_on_open` across HTTP Range requests, narrowed
  `PDFIUM_LOCK` per-page in `pdf_to_images` and `trim_margins`, bounded
  concurrent background jobs, capped Reader undo history to 192 MB per tab, and
  cleaned up leaked thumbnail canvases/blob URLs.
- **UI/UX, accessibility & i18n fixes.** Fixed `auto_ocr` and `monochrome`
  rendering as text boxes (`kind="check"`), fixed `show_if` array conditions
  (Comments `author`/`kind` filters), fixed `static/i18n.js` loading and
  `window.ZpdfI18n` registration, unified Settings primary `Save` to include AI
  Translation & Glossary fields, stopped 2 s Watch-folder polling from stealing
  focus or collapsing dropdowns, serialized language-pack downloads, added
  destructive-action confirmations, fixed `from-drawing` file picker filters,
  and styled Settings `<textarea>` / search controls and `.btn.sm` buttons.

## 0.63.0

Bilingual stacked mode, page range & auto-OCR translation, GPU acceleration, code/math/RTL/rotated/bookmark fidelity, and NLLB-200 3.3B.

- **Layout & content fidelity.** Preserves monospace code blocks and math
  formulas verbatim, keeps bold lead-in labels (e.g. **Note:** / **Skills:**),
  renders 90°/270° rotated margin text at its original orientation, translates
  PDF bookmarks (`/Outlines`) in `in-place` mode, and applies BiDi visual
  ordering + right-alignment for Arabic/Hebrew/Persian/Urdu (RTL) targets.
- **Bilingual stacked mode.** New `bilingual` output layout renders clean
  paginated PDFs with each translated paragraph stacked directly underneath its
  original in a subtle slate-blue accent.
- **Page range, Auto-OCR & GPU acceleration.** Added optional **Pages** range
  (`1-5, 8`) and **Auto-OCR scanned pages** checkbox to **Translate PDF**, plus
  automatic CUDA GPU detection (with CPU fallback) and tuned CPU threading in
  CTranslate2.
- **Maximum Offline Quality pack: NLLB-200 3.3B (`int8`, 3.38 GB).** Available
  as a 1-click download (`nllb-200-3.3b`) under **Settings → Language**,
  automatically preferred over 1.3B and 600M when installed.

## 0.62.1

Language module download sizes & progress bar, model caching, auto-detect, vertical headroom, and Smart AI connection test.

- **Language module download sizes & live progress bar.** Displays exact sizes
  for NLLB-200 (`645 MB`, `1.4 GB`) and ZPDF packs (and estimated sizes for
  Argos packs) in **Settings → Language**, shows on-disk size for installed
  packs, and streams real-time MB/GB & `%` progress with a **Cancel** button
  in both Settings and the inline Translate PDF download flow.
- **In-memory model LRU cache & reuse.** Keeps the active CTranslate2 model +
  tokenizer in memory (LRU size 2, auto-invalidated on `model.bin` update) and
  reuses one loaded translator across blocks, fallback pages, and annotations
  for 5–10× faster repeat and page-by-page translations.
- **Offline auto-detect source language.** Added zero-dependency script &
  language detection (`Auto-detect` default in **Translate PDF**).
- **Smart vertical headroom, cropped-page fix & scanned-PDF warning.** Uses
  available whitespace below non-table blocks so longer target languages (e.g.
  EN → ES/DE/FR) don't clip, accounts for non-zero `CropBox` offsets, and warns
  when pages have no selectable text (suggesting **Make searchable (OCR)**).
- **Multi-phase PDF translation progress & Smart AI Test connection button.**
  Reports distinct layout/translate/render phases and lets you verify local
  Ollama or API endpoints in 1 click under **Settings → Language**.

## 0.62.0

Smarter 100% offline PDF translation, NLLB-200 1.3B pack, and custom glossary.

- **Smarter offline translation pipeline (zero extra download).** Added
  abbreviation-safe & numbered-list-safe sentence splitting (preserving `Dr.`,
  `Inc.`, `U.S.`, `Fig. 2`, `Jan. 5`, `e.g.`, and `1. First item`),
  paragraph-level context chunking (up to 360 chars) for NLLB-200, multi-word
  ALL-CAPS heading normalization (keeping short acronyms like `PDF`/`USA`/`API`),
  bullet & `Label: <verbatim>` separation, length-bucketed CTranslate2 decoding
  with `repetition_penalty=1.2` and short-heading anti-hallucination retry, and
  CJK full-width / Latin punctuation polish.
- **Best Offline Quality pack: NLLB-200-distilled-1.3B (`int8`, 200 languages).**
  Available as a 1-click download (`nllb-200-1.3b`, ~1.4 GB) under **Settings →
  Language → Download language packs…** and automatically preferred over 600M
  when installed — zero LLM server required.
- **Custom Translation Glossary & Keep-Verbatim Terms.** Configurable under
  **Settings → Language** (`Term` to keep verbatim or `Source = Target` to
  force exact terminology), enforced deterministically in both offline
  CTranslate2 and Smart AI modes.

## 0.61.9

Bordered-page layout fix and Smart AI (context-aware LLM) translation engine.

- **Fixed bordered-page & multi-column layout regression.** Guarded
  `pdfplumber.find_tables()` so outer page borders and large boxed sections
  (resumes, forms, invoices) are never treated as 1×1 table cells, requiring
  real multi-row/multi-column tables with homogeneous font sizes and no large
  internal paragraph gaps, and restricted free-text centering to true solo
  centered titles.
- **Smart Context-Aware AI Translation Engine (Local Ollama / LM Studio or
  OpenAI-compatible API).** Configurable under **Settings → Language → PDF
  translation engine**; translates multi-block batches with full document
  context, natural idiomatic tone, and verbatim emails/URLs/numbers/codes —
  100% offline & free with local Ollama (e.g. `qwen2.5:7b` at
  `http://localhost:11434/v1`) or with any OpenAI-compatible HTTPS API key.

## 0.61.8

High-quality NLLB-200 offline translation engine, entity protection, and deeper PDF layout fidelity.

- **High-Quality Universal Offline Model — Meta NLLB-200 (`nllb-200`).**
  Downloadable with one click from **Settings → Language Packs**
  (**High-Quality Universal (NLLB-200 · 200 languages)**, ~615 MB streaming
  download, zero new dependencies). Automatically preferred over Argos
  OpenSubtitles models whenever installed for direct 200-language translation
  with much stronger accuracy on business, formal, and technical PDFs.
- **True content-stream text removal & deeper layout fidelity.** Removes
  original `BT … ET` text operators via `pikepdf` (preserving all images,
  logos, tables, borders, shadings, and gradients with zero whiteout patches
  and zero ghost text on Copy/Find), adds `pdfplumber.find_tables()` cell-aware
  bounds, and preserves `left`/`center`/`right` alignment and `bold`/`italic`
  font styles.
- **Verbatim entity protection.** Keeps standalone data cells verbatim and
  protects inline emails, URLs, phone numbers, currency amounts, ISO dates,
  and reference codes using collision-free numeric sentinels with an automatic
  translate-around fallback.

## 0.61.7

Major offline PDF translation upgrade: layout preservation, fluent CJK/neural quality, BPE tokenizer support, and one-click language pack downloads.

- **Layout-preserving PDF translation (`in-place` and `side-by-side`).**
  Original pages stay intact — preserving images, logos, tables, borders,
  colored banners, multi-column layouts, and heading font sizes — while
  translated blocks are overlaid in-place with sampled background colors,
  contrast checks, and CJK-aware auto-fit wrapping.
- **Major neural translation quality fix.** Eliminated `__ZTOK__` placeholder
  hallucinations on neural MT models, stripped leaked SentencePiece `▁`
  markers, added smart PDF paragraph/heading reflow, upgraded CTranslate2
  decoding (`beam_size=4`, `replace_unknowns=True`, `no_repeat_ngram_size=4`),
  and replaced ASCII-only wrapping with CJK-aware line wrapping.
- **Inline 1-click language pack download on the Translate PDF page.**
  Translating to a language whose pack isn't downloaded yet now offers a
  **Download pack (…) & translate** button directly on the page.
- **Automatic runtime self-healing & Argos 1.9 BPE support.** Automatically
  installs `ctranslate2` + `sentencepiece` when missing in non-frozen installs
  (respecting Offline mode and enterprise policies) and adds built-in
  subword-nmt `bpe.model` tokenizer support (e.g. Spanish → English).

## 0.61.6

Offline translation runtime fix and codebase solidification.

- **Offline translation runtime included in installer and in-app updater.**
  Fixed `Install ZPDF.cmd` (`install.ps1`), the in-app updater (`update.py`),
  and the lockfile generator (`lock.py`) to install `[app,ocr,translate]`
  (`ctranslate2` + `sentencepiece`) automatically with graceful fallback, and
  verified both modules inside the standalone app `--self-test` across Windows,
  macOS, and Linux.
- **Resource hygiene & zero-warning `pikepdf` opening.** Fixed an unclosed file
  handle in `redact.py`, added `core.open_pikepdf()` to eliminate spurious
  password warnings on unencrypted PDFs, and replaced deprecated Pillow
  `Image.getdata()` usage.
- **Static code-quality guardrails.** Added `tests/test_code_quality.py` to
  permanently enforce clean AST, zero bare `except:`, zero mutable defaults,
  zero unclosed inline `open()` calls, zero `shell=True`, and release metadata
  consistency.

## 0.61.5

Major performance optimizations for permanent content redaction and in-place
text editing (zero accuracy or security trade-offs).

- **3.8× faster content redaction (`redactcontent.py`).** Added a horizontal
  vertical-span fast-path in `_text()` to skip per-glyph matrix/quad checks on
  lines outside redaction boxes, added global bounding-box rejection to
  `_Areas` / `_center_in()`, and streamlined `_chars()` and `_same_places()`.
  50 dense pages dropped from `7.54s` to `1.97s` (`3.82×` faster), and 100-page
  `benchmark.py` RSS fell from `98 MB` to `62 MB`.
- **3.4× faster text editing (`textedit/rewrite.py`, `glyphs.py`).** Replaced
  per-character `get_text_range(i, 1)` FFI/UTF-16 decoding with direct
  `FPDFText_GetUnicode` (preserving PDFium `0x0002` line-end hyphen handling),
  cached `pypdfium2.raw`, reused `ctypes.c_double` origin buffers, and switched
  `_intact()` to `(0, 0)`-first neighbor lookup. 10 dense pages dropped from
  `1.87s` to `0.54s` (`3.45×` faster).

## 0.61.4

Windows standalone double-click bundle publishing, trimmed Linux packages,
multi-core process-pool batching, and Homebrew / winget manifest templates.

- **Windows standalone release asset (`.github/workflows/build-app.yml`).**
  Releases now publish `ZPDF-<version>-windows-standalone.zip` (+ `.sha256`)
  alongside the lightweight Python-installer `ZPDF-<version>-windows.zip`,
  macOS `.dmg`/`.zip`, and Linux `.deb`/`.zip`.
- **Trimmed Linux & standalone bundles (`packaging/build_app.py`,
  `packaging/build_linux.py`).** Excluded unused dev/test and Qt3D/Multimedia/
  Sql/Pdf modules, pruned non-essential `qtwebengine_locales` packs on Linux,
  and declared `Depends: libgl1, libegl1, libnss3, libxkbcommon-x11-0` in the
  `.deb` package metadata.
- **Multi-core batch processing (`core.py`).** Added `processes=True` mode to
  `core.batch_run()` using a spawned `ProcessPoolExecutor` with bounded
  concurrency, cancellation, and per-item error isolation to bypass the Python
  GIL on CPU-bound PDF batches.
- **Package-manager templates (`packaging/homebrew/zpdf.rb`,
  `packaging/winget/Tempura446.ZPDF.yaml`).** Added ready-to-use Homebrew Cask
  (macOS) and winget portable (Windows) manifest templates.

## 0.61.3

First full three-platform release (Windows, Linux, and macOS) with macOS
compatibility fixes and automated multiplatform package publishing.

- **Multiplatform release publishing (`.github/workflows/build-app.yml`,
  `.github/workflows/tests.yml`).** Releases now automatically publish Windows
  (`.zip`), Linux (`.zip` and `.deb`), and macOS (`.dmg` and `.zip`) packages
  with `.sha256` checksums (and optional `.sig` Ed25519 signatures) to
  `Tempura-446/ZPDF-releases`, backed by full `pytest` CI across Ubuntu,
  Windows, and macOS.
- **macOS compatibility fixes (`textedit/rewrite.py`, `gui.py`, `watch.py`).**
  Resolved PDF Base-14 standard fonts (`Times`, `Helvetica`, `Courier`) before
  macOS system fonts so text editing matches Windows and Linux consistently;
  added `ps`-based browser-profile process cleanup on macOS where `/proc` is
  absent; and included `st_ctime` in `watch._arrived()` for macOS APFS
  backdated-mtime handling.

## 0.61.2

Comprehensive security, reliability, and audit remediation across administrator
policies, security profiles, recursive redaction verification, process
isolation, attachment extraction, and local HTTP server hardening.

- **Administrator policy enforcement (`policy.py`, `ocr.py`, `i18n.py`,
  `escl.py`, `update.py`, `certsign.py`, `server/reader_routes.py`,
  `ZPDF.adml`).** Wired production enforcement across all 7 administrator
  policies (`disable_network`, `disable_updates`, `disable_password_removal`,
  `require_make_safe_on_open`, `force_security_profile`, `fips_mode`, and
  validated `trust_list_paths` with symlink/traversal guards merged into
  digital signature verification). Clarified FIPS algorithm-policy wording.
- **Security Profile password-removal fix (`secprofiles.py`, `core.py`).**
  Closed the `_internal=True` policy bypass in `core.decrypt()` and enforced
  `disable_password_removal`, `force_security_profile`, `require_make_safe_on_open`,
  and atomic output writes in `secprofiles.apply_profile()`.
- **Recursive attachment redaction verification (`redact.py`).** Upgraded
  `check_redacted()` with format-aware inspection of embedded PDFs, Office
  Open XML documents (`.docx`, `.xlsx`, `.pptx`), and ZIP archives under
  depth, entry-count, decompressed-size, and compression-ratio limits; flagged
  encrypted, oversized, and unsupported binary attachments as
  `verification_incomplete`.
- **Process isolation & attachment extraction hardening (`isolation.py`,
  `core.py`).** Fixed the multiprocessing pipe-buffer deadlock on multi-megabyte
  payloads by draining `out_q` before `proc.join()`, added cancellation support
  and guaranteed handle/process cleanup, stripped Unicode bidi/control/drive
  prefixes from extracted attachment names, blocked symlink escapes, and added
  a 250 MB aggregate attachment extraction cap.
- **Update, HTTP server, audit log & OCR fixes (`update.py`, `relsign.py`,
  `gui.py`, `server/common.py`, `auditlog.py`, `ocr.py`).** Hardened update
  zip extraction against symlinks/zip-bombs/corrupt archives and added downgrade
  protection; validated `Content-Length` headers against negative/malformed
  values; added recursive sensitive-key redaction to `auditlog._clean_details()`;
  and vectorized `ocr._looks_grey()` with NumPy (removing Pillow 14
  `Image.getdata()` deprecation).

## 0.61.1

Source-code security hardening and desktop GUI bug fixes following a full
backend and frontend audit.

- **In-place compression safety (`core.py`).** Fixed an in-place
  `compress(doc, doc)` edge case where an already-optimal PDF could be
  overwritten before comparing sizes; now writes to a temporary file first and
  keeps the original intact whenever compression does not shrink it. Also
  validates non-numeric `target_mb` input cleanly in the GUI.
- **Audit log & profile export hardening (`auditlog.py`, `redact.py`,
  `secprofiles.py`).** Added cross-process file locking (`fcntl.flock` /
  `msvcrt.locking`) and owner-only `0o600` permissions on `audit.jsonl`,
  neutralized CSV formula-injection prefixes (`=`, `+`, `-`, `@`) in exported
  audit and redaction logs, stripped stored passwords from exported security
  profile JSON files, and switched custom profile saves to atomic private
  writes.
- **Enterprise policy & pypdf 8.0 compatibility (`update.py`, `outline.py`).**
  Enforced `disable_updates` / `disable_network` policies in `update.check()`,
  and migrated `add_outline_item()` calls to keyword arguments ahead of
  pypdf 8.0.
- **GUI live redaction preview, Reader integrity toasts & Settings audit log
  (`gui.html`, `tools.js`, `reader-save.js`, `settings.js`).** Fixed live
  striped match previews in **Redact** for all regulated presets (`SSN`, `EIN`,
  `UK NI`, `IBAN`, Luhn `credit_card`) and custom regular expressions; surfaced
  Reader text-edit visual-cover and visual-check warnings from `X-Pdfm-Summary`
  and `X-Pdfm-Visual`; added **Security audit log & policies** (View / Verify
  integrity) to Settings; and locked Update controls in Settings when disabled
  by administrator policy.

## 0.61.0

Enterprise security controls, major functional depth upgrades across
compression, comparison, redaction, and Excel conversion, and full Release
Candidate validation.

- **Security Profiles, Dynamic Print Watermarks & Tamper-Evident Audit Log
  (Security Phase 7, `secprofiles.py`, `auditlog.py`).** Added named Security
  Profiles (`Confidential`, `Internal`, `Public Share`, plus custom
  exportable/importable profiles) available in both the desktop GUI
  (**Security profile** tool) and CLI (`pdfm profile`), dynamic traceable
  print/export watermarks (`{user}`, `{date}`, `{time}`, `{datetime}`,
  `{file}`), and a local SHA-256 hash-chained audit log (`pdfm audit` +
  `GET /api/audit`).
- **Enterprise Policies (GPO/ADMX), FIPS Mode, Offline Updates & Process
  Isolation (Security Phase 8, `policy.py`, `isolation.py`).** Added
  precedence-ordered administrator policy loading (`HKLM\Software\Policies\ZPDF`
  > `HKCU` > JSON policy file) with Windows Group Policy/Intune `ZPDF.admx` /
  `ZPDF.adml` templates, FIPS-approved cryptography enforcement, password-removal
  locking in `core.decrypt()`, offline local/UNC update channel discovery,
  `pdfm policy show` + `GET /api/policy`, and spawned child-process
  timeout/memory isolation (`isolation.run_isolated()`).
- **Smart Target-Size Compression (`core.compress()`, GUI & CLI).** Added
  `--target-mb` / **Target file size in MB** quality-preserving auto-tuning
  ladder, a no-bloat guarantee (`keep_smaller=True`) so already-optimal PDFs
  never grow larger, and structured before/after savings statistics.
- **Comparison Depth (`compare.py`, GUI & CLI).** Added `both`, `text`, and
  `visual` comparison modes, JSON-safe `compare_summary()` without PDF
  generation, detailed changed/added/removed/reordered/low-confidence summary
  counts, and optional JSON diff export (`pdfm compare --mode --json`).
- **Regulated Redaction in GUI (`redact.py`, `operations.py`).** Exposed US SSN,
  US EIN, UK National Insurance, EU/International IBAN, Luhn-verified payment
  cards, custom regular expressions, FOIA/GDPR reason-code stamps, and
  downloadable JSON/CSV redaction logs directly in the desktop app.
- **PDF → Excel Auto-OCR & Styling, plus Reader Text-Edit Integrity Headers
  (`tables.py`, `reader_routes.py`).** Added automatic OCR fallback (`auto_ocr`)
  when extracting tables from scanned PDFs, subtle header shading and cell
  borders in `.xlsx` output, and `X-Pdfm-Summary` / `X-Pdfm-Visual` integrity
  headers from the Reader text-edit endpoint.
- **Release Candidate Validation (`docs/RC_VALIDATION_REPORT.md`).** Verified
  across Linux (`Python 3.10`, `3.12`, `3.13`), Windows (`Python 3.13`, E2E),
  CodeQL, 500-page performance benchmarks, wheel clean-venv install, and
  failure/recovery regression tests (`tests/test_rc_failure_recovery.py`).

## 0.60.4

Major six-phase engineering hardening release covering permanent redaction
security, text-editing integrity, scanned & digital PDF comparison, security and
reliability hardening, streaming performance, and release-readiness parity.

- **Redaction security remediation (Phase 1, `redact.py` & `redactcontent.py`).**
  Coordinate-based redactions now scrub matching bookmark titles, annotations,
  form fields, and structure-tree `/ActualText`/`/Alt`, verify the written file
  for any surviving copies, and safely handle nested Form XObjects and content
  streams.
- **Text editing integrity (Phase 2, `textedit/`).** Added
  `require_permanent=True` (refusing fallback to visual cover-ups when text
  operators cannot be cleanly removed) and `verify_visual=True` (before/after
  crop verification to detect clipping or overlap), alongside improved font and
  layout safety.
- **PDF comparison engine improvements (Phase 3, `compare.py`).** Multi-signal
  page alignment (text, visual perceptual hashes, dimensions) with confidence
  scores for digital, scanned, and mixed PDFs; streaming memory management for
  large documents; and aspect-ratio-preserving visual diffs when page sizes
  differ.
- **Security & reliability hardening (Phase 4).** Hardened password/encryption
  handling, certificate/signature validation (`certsign.py`), safe attachment
  extraction against path traversal and symlinks, temporary-file cleanup, and
  secret scrubbing in diagnostic logs (`applog.py`).
- **Performance & scalability (Phase 5, `redact.py`, `core.py`,
  `packaging/benchmark.py`).** Streaming one-page-at-a-time raster redaction
  (`_iter_render_redacted()`, cutting 30-page 150-DPI render RSS by 75% and
  speeding up end-to-end raster redaction by 15.6%), bounded concurrent
  `core.batch_run()` with per-item error isolation and cancellation, and a
  reproducible CLI benchmark harness (`packaging/benchmark.py`).
- **Product quality & CLI/GUI parity (Phase 6).** Synced `requirements.txt` with
  `pyproject.toml` (`numpy>=1.24`), added the `translate` extra to third-party
  license notices (`notices.py`), unified secret-safe OS error formatting across
  CLI and GUI (`applog.format_user_error()`), added CLI warnings when mutating
  digitally signed PDFs, and published `docs/RELEASE_READINESS.md`.

## 0.60.3

Complete offline PDF translation out of the box: bundles the CTranslate2 +
SentencePiece runtime, adds one-click hybrid language pack downloads in Settings
and the Reader, automatic English pivoting, and full Unicode/CJK PDF font
rendering.

- **Bundled offline translation runtime.** Added `ctranslate2` and
  `sentencepiece` (CPU-only wheels) to ZPDF's optional `translate` / `all` /
  `build` extras and standalone PyInstaller builds so offline translation works
  immediately after downloading a pack.
- **Hybrid one-click language pack catalog & downloader (`i18n.py`).** Settings
  → Language now includes a filterable **Download language packs…** browser that
  fetches curated SHA-256-verified packs (`zh-Hans`, `es`, `fr`, `de`, `ja`,
  `ko`, `ar`) from `ZPDF-releases` (`langpacks-v1`) and falls back to Argos
  Translate's open-source model index for 30+ additional languages. Manual file
  install also supports `.argosmodel` archives directly.
- **Reader one-click download, English pivoting & Unicode PDF fonts
  (`translate.py`).** Expanded Translate PDF and Reader **Translate this page…**
  to 18 languages, added a one-click **Download pack now** button when a pack is
  missing, added automatic `src → en → dst` pivoting when no direct pair is
  installed, and switched translated PDF pages to Unicode-capable fonts via
  `fonts.font_for()`.

## 0.60.2

Enterprise digital signatures (PAdES baseline levels, DocMDP certifying
signatures, FieldMDP form-field locking, detached `.p7s` signatures, and ETSI
XML/PDF validation reports), Smart Filing Rules GUI in Settings & Watch
folders, startup UI language auto-loading, and automated GUI wiring checks.

- **PAdES baseline levels, DocMDP & FieldMDP (`certsign.py`).** Choose PAdES
  level `B-B`, `B-T`, `B-LT`, or `B-LTA` (ETSI EN 319 142) when signing with a
  Digital ID, certify documents with DocMDP permissions (`no-changes`,
  `fill-and-sign`, or `fill-sign-comment`), lock form fields upon signing via
  FieldMDP (`lock_fields`), create and verify detached CMS/CAdES `.p7s`
  signatures (`sign_detached()` / `verify_detached()`), and export signature
  validation reports as plain text (`.txt`), formatted PDF (`.pdf`), or ETSI
  XML (`.xml`).
- **Smart Filing Rules in Settings & Watch folders.** Added the **Auto-rename &
  file results using Smart Filing Rules** toggle when adding a Watch folder,
  plus a **Smart filing rules** section in Settings to load starter rules
  (Invoices, Receipts, Contracts, Statements) and preview rules against any
  sample PDF.
- **Startup UI language & Translate icon.** Saved interface languages now load
  automatically at startup (`ZpdfI18n.load()`), and the **Translate PDF
  (offline)** tool has its own dedicated icon in the sidebar and command
  palette.

## 0.60.1

Wires offline PDF translation and language pack management into the desktop
GUI, fixes locale bundling in standalone PyInstaller builds, and adds Linux
and macOS desktop packaging & unified 3-OS release updates.

- **Offline translation & language packs in the GUI.** Added **Translate PDF
  (offline)** under **Convert** tools (side-by-side PDF, plain text `.txt`, or
  in-place PDF), **Translate this page…** in the reader's **More** menu and
  command palette (`Ctrl+K`), and **Settings → Language & offline packs** to
  switch interface language and install/remove `.zip` language packs.
- **Standalone PyInstaller locales fix.** Bundled `pdfmanager/locales` in
  `packaging/build_app.py` so standalone builds include all built-in starter
  locales (`en`, `zh-Hans`, `es`, `fr`, `de`).
- **Linux & macOS builds and 3-OS updater.** Added Linux desktop integration
  (`.desktop` entry, Nautilus/KDE actions, distro hints, `.deb` and AppDir
  packaging, SANE `scanimage` scanning), macOS `.app` `Info.plist` PDF
  associations, unsigned `.dmg` packaging + Finder Quick Actions, and OS-aware
  release asset selection in `update.py`.

## 0.60.0

Full offline Language Packs & Translation suite (UI internationalization,
starter locales, offline PDF translation in three output modes, and
language-pack OCR models and multilingual Search by Meaning), plus a CAD
form-detection fix.

- **Starter UI locales & language pack builder.** Added built-in starter
  locales for Simplified Chinese (`zh-Hans`), Spanish (`es`), French (`fr`),
  and German (`de`), catalog validation (`validate_catalog()`), RTL layout
  support, and `packaging/build_langpack.py` to build SHA-256 verified
  `ZPDF-lang-<code>-<version>.zip` packs with optional OCR and meaning-search
  assets.
- **Offline PDF translation engine.** Translate PDFs completely offline via
  CTranslate2 / SentencePiece or Argos Translate models in installed language
  packs using `pdfm translate <input.pdf> --to <lang>` or `POST /api/translate/page`
  for single-page reader translation. Supports three output modes:
  `side-by-side` (double-width facing pages), `text` (`.txt`), and `in-place`
  (translated PDF with annotation/widget text translation), while preserving
  URLs, emails, dates, numbers, and reference codes (e.g. `INV-2026-118`)
  verbatim.
- **Multilingual OCR & Search by Meaning via language packs.** OCR now resolves
  offline recognition models bundled inside installed language packs
  (`<data_dir>/locales/<code>/ocr/*.onnx`) before attempting any download, and
  accepts both BCP-47 and Tesseract language codes. Search by Meaning merges
  multilingual `words.npz` tables from installed packs and automatically
  refreshes cached page vectors when packs are installed or removed.
- **Bug fix: CAD drawing form banner.** Suppressed the false *"This looks like
  a form to fill in"* banner on plain CAD drawings in `formdetect.py`.

## 0.59.0

Compare documents side by side in the reader, crop pages visually, run print
preflight checks, automatically rename and file PDFs by content rules, and
verify published releases with Ed25519 signatures.

- **Side-by-side split view in the reader.** Press `Ctrl+\` (or choose **Split
  view** from the **More** menu or command palette) to open a second pane
  beside the active document with a draggable divider. View either a second
  open tab or an independent second view of the same document, toggle **Sync
  scroll** with **Lock offset** for revisions with extra cover pages, and
  switch panes with `F6` / `Ctrl+Shift+\`.
- **Interactive visual crop & Booklet live preview.** Choose **Crop pages
  visually…** in the reader to drag a shaded crop rectangle with corner/edge
  handles and live `in` / `mm` / `pt` dimensions across rotated pages, apply to
  this/odd/even/range/all pages with optional permanent trim and full
  Undo/Redo. The **Booklet** tool now also shows a live first-sheet preview
  alongside **Pages per sheet (N-up)**.
- **Print preflight check & safe fixes.** Run `pdfm preflight` or open **Print
  preflight check…** in the reader to inspect effective image DPI, unembedded
  or Type 3 fonts, RGB/CMYK/Spot colour spaces, transparency, page box bleed,
  mixed page sizes, hairline strokes, and rich-black small text — with
  click-to-jump page navigation and one-click **Normalize page sizes** and
  **Add 3 mm bleed + crop marks** fixes.
- **Smart auto-rename & filing rules.** Automatically rename and file PDFs
  based on dates, text, metadata, or named regex captures using `pdfm
  auto-file` (dry-run by default, `--apply` with collision suffixes and
  `--undo` rollback), `/api/filing/rules` & `/api/filing/preview`, and optional
  auto-filing on Watch folders.
- **Ed25519 release signing support.** Added `pdfmanager/relsign.py`,
  `packaging/release.py --keygen` / `--sign-key`, and signature verification in
  the built-in updater so signed releases are cryptographically verified before
  installing.
- **Internationalization (i18n) foundation.** Added `pdfmanager/i18n.py`,
  `locales/en.json`, `static/i18n.js`, RTL direction support, and offline
  language pack install/remove endpoints (`/api/i18n/*`) ready for language
  packs.

## 0.58.0

Export PDFs and review comments to Markdown, read hard scans and scanned tables
more accurately and faster with Better OCR, and check OCR results directly in
the reader.

- **PDF to Markdown export.** Convert any PDF (including headings, lists,
  tables, links, and extracted images) to clean Markdown from the **Convert**
  tool or CLI (`pdfm to-md`), with an option to include page markers.
- **Review summary export.** Export annotations and comments from a PDF as a
  structured Markdown review summary, with filters by author, annotation type,
  or page range.
- **Better OCR on hard pages.** Built-in OCR now offers a **Best accuracy**
  model tier alongside **Fast**, with automatic preprocessing (deskew,
  denoise, adaptive contrast, de-shadowing, and resolution upscaling) and
  low-confidence line retries for faint, skewed, or photographed scans.
- **Check OCR mode in the reader.** Open **Check OCR** in the reader to review
  an OCR confidence report, jump directly to low-confidence ("unsure") words
  highlighted on the page, and fix misread text in place.
- **Scanned tables & numeric refinement.** OCR now detects ruled and borderless
  tables on scanned pages, reads cells individually, refines numeric/currency
  cells, and feeds exact table grids into **PDF → Excel** and **PDF → Markdown**.
- **Faster multi-page OCR.** Multi-page OCR runs across parallel worker
  processes, skips blank or duplicate pages automatically, and uses DirectML
  GPU acceleration when available with seamless CPU fallback.
- **Architecture modularization.** Split ZPDF's largest monolithic files
  (`gui.py` → `pdfmanager/server/`, `gui.html` → declarative HTML + `static/app.css`
  and focused JS controllers, `static/reader.js` → `reader-nav.js` /
  `reader-render.js` / `reader-save.js`, `forms.py` → `pdfmanager/forms/`,
  `textedit.py` → `pdfmanager/textedit/`) with zero behaviour changes to keep
  upcoming UI and security tracks clean and maintainable.

## 0.57.0

Author and preview fillable forms in the reader, convert CAD drawings (DXF/DWG)
and manage drawing sheet sets, and reflow multi-line paragraphs around pictures,
across pages, and in CJK and right-to-left scripts.

- **Prepare form mode in the reader.** Open **Prepare form** from the
  reader's **More** menu, the command palette (`Ctrl+K`), or the
  "Make it fillable" bar on a printed form. A toolbar opens with nine field
  types — **Text**, **Multi-line**, **Checkbox**, **Radio**, **Dropdown**,
  **List**, **Date**, **Signature**, and **Button** — and every field on the
  page is shown with its name and corner handles.
- **Draw and arrange fields directly on the page.** Click or drag to add a
  field, click to select (`Shift+click` or drag a box to select several),
  drag to move, drag a corner handle to resize, nudge with the arrow keys
  (`Shift` for larger steps), `Ctrl+D` to duplicate, `Ctrl+C` / `Ctrl+V` to
  copy and paste (including onto another page), and `Delete` to remove.
- **Find fields from the bar.** **Find fields** runs ZPDF's automatic field
  finder and adds what it discovers as ordinary, editable fields. Every edit
  supports **Undo**, **Redo**, the unsaved dot, and **Save**.
- **List boxes and push buttons.** Form creation now also supports open
  **List** boxes and **Button** fields in both the reader and the Python/CLI
  engine.
- **Field properties panel.** Selecting one or more fields in **Prepare
  form** opens their properties in the right-hand panel: **General** (name,
  tooltip, required, read-only, visibility), **Look** (font, size or auto,
  text, fill and border colours, border width, alignment), **Text field**
  (default value, max length, comb boxes, multi-line, password, scroll),
  **Choices** (shown and export values, drag to reorder, default choice,
  allow typing or selecting several), **Checkbox / Radio** (tick style,
  export value, checked by default, radio group), **Format** (numbers,
  currency, percentages, dates, times, phone, ZIP/postcode, custom masks),
  **Validation** (number range or regex pattern), and **Calculation** (sum,
  product, average, min, max with **Pick fields on page**, or a formula).
  Selecting several fields edits what they share.
- **Layout help, guides, and field tables.** Dragging or resizing a field
  snaps to other fields' edges and centres as well as the page's own lines
  (hold `Alt` to move freely). With several fields selected, align edges or
  centres, match width, height, or size, or distribute evenly. With one
  field selected, **Copy to pages** duplicates it across pages (keeping one
  shared name or numbering each copy) and **Make a table** turns it into a
  grid of numbered fields.
- **Tab order and the Fields list.** In **Prepare form**, every field shows
  its tab-order number, and a **Fields** tab in the left sidebar lists all
  fields page by page. Click a field to select it, double-click to rename
  it in place, drag rows to change the tab order, or reset a page with
  **Order by rows** or **Order by columns**.
- **Preview and Check form.** Switch on **Preview** in **Prepare form** to
  try filling in the form with formatting, validation, and calculations
  running live; values typed in Preview are discarded when you switch back
  unless you choose **Keep as default values**. **Check form** scans for
  missing tooltips, duplicate names with different types, off-page or
  overlapping fields, required read-only fields, and calculations that name a
  missing field, and clicking any item selects that field on the page.
- **Form data and Fill many.** Use the **Data** menu in **Prepare form** to
  **Clear form**, **Import data** from FDF, XFDF, CSV, or JSON, or **Export
  data** in any of those formats. A new **Fill many (mail merge)** tool fills
  one PDF per row of a CSV, Excel (`.xlsx`), or JSON file and names each
  output from a chosen column.
- **Buttons, actions, and show/hide fields.** Give any **Button** field a
  label and an action — **Reset form** (all or chosen fields), **Print**,
  **Go to page**, **Open web link**, or **Send by email** (`mailto:` with
  FDF data or PDF attachment choice) — and configure any **Checkbox** to show
  or hide chosen fields when ticked. Both work live in the reader and are
  saved as standard PDF actions.
- **PDF ↔ DXF and DWG drawings.** Export vector PDFs to CAD DXF (**PDF → DXF**
  and `pdfm to-dxf`), preserving drawing scale (`/VP /Measure` or an explicit
  scale), layers, colours, line weights, arcs/circles, solid fills, and text.
  Convert `.dxf` drawings (and `.dwg` when the free ODA File Converter is
  installed) to layered, scaled PDFs with **Drawing → PDF**, `pdfm from-dxf`,
  or by opening a `.dxf` / `.dwg` directly in the reader.
- **Drawing sheet sets.** Split a multi-sheet drawing PDF into one file per
  sheet named from its title block (e.g. `A-101 Floor plan.pdf`), set PDF page
  labels to the sheet numbers, automatically add clickable links from detail
  references (`2/A-102`, `SEE A-201`) to the target sheet, and compare two
  revisions of a set matched by sheet number rather than page order
  (**Sheet sets**, **Compare sheet sets**, and `pdfm sheet-split` /
  `sheet-name` / `sheet-link` / `sheet-compare`).
- **Paragraph shape when rewriting text.** Rewriting a bulleted or numbered
  item now leaves the bullet or number in place and wraps continuation lines
  under the text; first-line indents are preserved; `Shift+click` on a second
  paragraph edits consecutive paragraphs together (with `Enter` starting a new
  paragraph at the document's own spacing and `Shift+Enter` making a soft line
  break); and unchanged leading lines before the first edited word are left
  byte-identical in the page's content stream.
- **Flow around pictures and onto the next page.** Rewritten paragraphs wrap
  shorter beside pictures or filled boxes and expand to full column width
  below them without overlapping. When a paragraph overflows the bottom of a
  page, the reader offers **Continue on the next page** (flowing overflow
  lines to the top of the next page's column and shifting its text down) or
  **Add a page** on the last page, alongside **Shrink to fit**.
- **CJK and right-to-left paragraph reflow.** Chinese, Japanese, and Korean
  paragraphs wrap between characters while keeping kinsoku punctuation rules
  and Latin words intact, and justify by spreading inter-character spacing.
  Right-to-left paragraphs (Hebrew and Arabic) fill lines right-to-left using
  Unicode bidi visual ordering while keeping embedded Latin words and numbers
  left-to-right.

## 0.56.0

Switch a form's checkboxes, radio buttons and signature fields, and change
a text field's format and total.

- **More type switches on a form's own fields.** In **Make fillable**, a
  tick box can become a group of radio buttons (one button to start with,
  keeping its name, place, whether it's required and whether it's ticked),
  and a group of radio buttons can become separate tick boxes named from
  their values. An unsigned signature field and a text box, multi-line
  text box, dropdown or list can also become one another (a filled field
  is emptied when it becomes a signature, and ZPDF says so; a signed
  signature field stays locked).
- **Format, range and total of an existing text field.** **Make fillable**
  now reads a text field's format (numbers, amounts, money, percentages,
  dates, US phone numbers and ZIP codes), its minimum and maximum, and its
  calculation (sum, product, average, minimum, maximum or a simple formula
  over field names such as `Qty * Price`), shows **Format** and **Sum of**
  when the field is clicked, and writes changes to them with the form's
  calculation order kept right. A custom script that isn't one of these is
  labelled *Custom script* and left untouched unless replaced.
- On the command line, a change in the `--edit` file also takes `"format"`,
  `"decimals"`, `"separators"`, `"currency"`, `"currency_after"`, `"date"`,
  `"min"`, `"max"` and `"calculate"`.
- **Feeder scanning that finishes the stack without stopping after a page or
  two.** **Scan** no longer lets its background scanner check open a
  Windows driver while a scan is starting, reconnects between sheets when a
  driver closes its session after each page, remembers when a driver only
  gives bitmaps, and treats `404` / `409` / `500` or an empty answer after
  the last sheet in the feeder as the end of the stack rather than a
  failure.

## 0.55.0

Turn a form's text box into a dropdown, and back.

- **A field that holds words can become another kind that does.** In
  **Make fillable**, click one of the file's own text boxes and choose
  Dropdown under Type (and give it its choices), or turn a dropdown into a
  text box, or a text box into several lines. It keeps its name, place,
  tooltip and whether it's required, and a total that adds it up still
  does.
- What it's set to is kept when the new kind can hold it: a text box
  filled with "10" stays 10 as a dropdown offering 10. If it isn't one of
  the choices, the field is emptied and ZPDF says so.
- A text box that only took numbers or dates loses that rule when it
  becomes a dropdown: its choices are the rule now.
- On the command line the `--edit` file's `"type"` also takes `"list"` (a
  list that stays open on the page).
- Tick boxes, radio buttons, buttons and signature fields still can't
  become another type.
- Fixed: **Sign** used just after a file opened sometimes placed nothing
  and said "The signature couldn't be placed": turning the picture tool on
  could redraw the page, and the signature was aimed at the page as it was
  before.

## 0.54.0

Send a form field to another page.

- **A field a form already has can go to another page.** In **Make
  fillable**, click the field and choose its new page in the bar ("Page").
  It keeps its place on the paper, its name, its look and what it's set
  to; a total that adds it up still does. If the new page is smaller and
  the field wouldn't be on it, it is moved just far enough to be, and ZPDF
  says so. On its new page it comes last when tabbing through the fields.
- One button of a group of radio buttons can go by itself: the group then
  spans two pages.
- On the command line, a change in the `--edit` file takes `"to_page"`.

## 0.53.0

Scanners that only have a TWAIN driver, through NAPS2.

- **If NAPS2 is installed, ZPDF scans with it.** NAPS2 (free, naps2.com)
  drives scanners that only come with a TWAIN driver, older 32-bit ones
  too. With it on the PC, those scanners show in the Scan page's list
  marked "through NAPS2", and Scan takes their pages: the glass, the
  feeder, both sides, colour, grey or black and white, at the resolution
  you choose. The pages then go through ZPDF's own clean-up and OCR like
  any other scan. Cancel stops NAPS2.
- ZPDF doesn't contain NAPS2 and installs nothing: without it, nothing
  changes. "My scanner isn't listed…" on the Scan page says how to get it.
- Pages scanned this way come in together when NAPS2 has finished, not one
  by one.
- **Not tried on a real TWAIN scanner yet.** It was checked on a PC with
  NAPS2 8.6.0 installed (found where its installer puts it; its words for
  a scanner that's missing or offline are understood), but that PC has no
  TWAIN scanner.
- **The list of scanners no longer waits most of a minute** when a scanner
  Windows knows is switched off or asleep. Windows names its scanners at
  once; asking each whether it has a feeder is now done beside the list.
  Until a scanner has answered, both the glass and the feeder are offered.

## 0.52.0

- **Fixed: ZPDF could close by itself when a PDF with web links was
  opened.** The check for links that show one address and go to another
  read the page's words at the same moment as something else in ZPDF used
  the same part (a thumbnail, another file), which can end the whole app.
  It now waits its turn like everything else.
- **Fixed: with Links on, a click on a link sometimes asked "Open this
  link?"** instead of opening the box to change it: on pages with many
  annotations before the link.

## 0.51.0

Sturdier markups, from the review of the code.

- **A comment can't make a markup unselectable any more.** An ellipse with
  a comment ending like "(2 of 3)", or a line with corners whose comment
  had a degree sign, looked like one of ZPDF's measurements and couldn't
  be selected or changed. Markups drawn from now on say what drew them,
  so their comments don't matter; the quantity schedule uses the same
  mark. Files from before are read as they were.
- Dragging a markup redraws its outline once a frame at most, which is
  smoother on busy pages.
- Inside: one place puts a new annotation on its page, and changing a
  markup no longer adds a spare one and takes it out again.

## 0.50.0

- **Fixed: choosing Highlight, Text or Draw marked the file as changed.**
  On a document that already has a text box (a callout, typed text),
  turning on one of these tools made Save turn red although nothing was
  changed. It no longer does; a real change is still noticed.

## 0.49.0

Nudging a markup is quicker and tidier.

- **The arrow keys move a markup the way a drag does.** Its outline moves
  at once with every press; the file is written once, when the keys have
  rested for a moment. A held key, or a run of presses, is one change and
  one step for Undo, however long the file takes to write
  (also through the pause before a held key starts repeating).
- Anything else you do meanwhile (a colour, Save, another tool, a press on
  the page, Esc) writes the presses made so far first.
- **Less waiting on large files:** after a markup is changed, the file is
  no longer sent a second time just to list its markups again.

## 0.48.0

Stamps of your own.

- **Your stamps.** In the reader's Stamp list, "Your stamps…" opens a box
  where you add stamps with your own words (CHECKED, PAID, ISSUED FOR
  TENDER…), each with its colour and with or without your name and the
  date under it. Change or remove them there too.
- They show in the Stamp list under **Yours**, next to the built-in ones,
  and are still there the next time ZPDF starts. Choosing one sets "Name
  and date" the way it was saved; a stamp you just added is the one
  chosen.
- "Your own words…" is still there for words you need once.
- ZPDF keeps up to 30 stamps of your own, in its settings on this PC.
- A stamp with many words is placed wider with a click, so the words can
  be read.

## 0.47.0

Change a markup after you've placed it.

- **Select, move and reshape.** With Shapes, Stamps or Note on in the
  annotate bar, press on a markup you made with ZPDF: handles appear on its
  corners, ends or points. Drag a handle to reshape it, or the markup
  itself to move it. It works for rectangles, ellipses, clouds (also the
  ones through clicked points), lines, arrows, lines with corners,
  callouts (the point it's about and its box), dimensions, stamps and
  notes.
- **A dimension follows its ends:** drag an end and its length is worked
  out again from the sheet's scale; the end snaps onto the drawing's lines
  as when you drew it (hold Alt to put it exactly where you let go).
- **Keys:** Delete removes the selected markup, the arrow keys nudge it (a
  point at a time, ten with Shift), Esc lets go. Each change is one step
  for Undo.
- **Colour and thickness** from the bar change the selected markup.
  Double-click a callout (or press Enter) to change its words.
- A changed markup is still the same annotation: its place in the page's
  order, who made it and when, and the replies to it are kept.
- Markups made by other programs, measurements and highlights aren't
  changed this way yet; ZPDF says so if you try through the command set.
- **From the check on Windows:** an arrow key held down moves the markup
  by every press (they're added up while the file is written) and no
  longer scrolls the page; a double-click on a callout opens its words
  (Enter does too); the bar's bin removes the selected markup; a cloud is
  taken by a press on its bumps, however thick its line; Esc while an
  arrow key is held lets go for good.
- **From a review of the code:** a drag that starts on a markup that
  isn't selected draws a new shape (a dimension continued from another's
  end), and a click selects it; the arrow keys move a markup the way the
  page is seen, also on a turned page; nudges made one after another are
  one step for Undo; a comment written on a dimension no longer becomes
  its measurement when it's moved; a dimension keeps the scale it was
  drawn with when an end is dragged; comments brought in from a file
  aren't offered for redrawing as ZPDF's own; keys pressed in the page
  list are no longer also the selected markup's; a markup stays selected
  through Undo and Redo; its keys work straight away wherever the focus
  was before it was pressed (a button of the bar, the page list).
- **Web page to PDF:** when the browser stalls and the page is tried
  again, the second try uses another installed browser (Chrome after Edge,
  say) when there is one.
- **Fixed: a network scanner failing with "error 0x80190199".** Through
  Windows' own driver for network scanners, that code is the scanner
  answering "these settings conflict". ZPDF now tries once more with only
  the settings that matter (in grey where the scanner has no black and
  white, made black and white afterwards), and if the scanner still
  refuses says so in words and points to its "(network)" entry in the
  list, where ZPDF talks to the scanner directly.
- **Fixed: a scan failing with "'NoneType' object has no attribute
  'GetType'".** A scanner's driver sometimes hands back nothing (no
  picture, no error). ZPDF now tries once more, and if that gives nothing
  either says so in plain words.

## 0.46.0

Watch folders keep working with the window closed.

- **In the background.** While a folder is being watched, closing ZPDF's
  window can leave ZPDF running as an icon in the notification area (by
  the clock). It keeps doing each file that arrives and says so from the
  icon. The first time, ZPDF asks; the answer is kept and can be changed
  under Settings → Watch folders (ask me, keep watching, or close).
- **The icon:** a click opens ZPDF again; a right-click offers Open ZPDF,
  Pause watching (or Resume) and Quit ZPDF. Opening a PDF from Explorer
  brings the window back too.
- **Start when I sign in** (Settings → Watch folders): ZPDF starts with no
  window, only the icon, so scans are picked up from the moment you sign
  in. It's off unless you turn it on, needs no administrator rights, shows
  in Windows' own Startup apps list, and is removed when ZPDF is
  uninstalled.
- Nothing runs in the background unless a folder is being watched: with no
  watch folder, or all of them paused, closing the window closes ZPDF as
  before.
- Unsaved work is never lost to this: it stays open in the hidden window,
  and Quit from the icon brings the window back to ask about it.
- While ZPDF keeps watching, Settings → Watch folders also offers **quit
  ZPDF now**, besides Quit in the icon's menu.
- For now this needs Windows and ZPDF's own window (the normal installed
  app). Where it can't work, Settings says why.
- Tried on a real PC: hiding to the icon and coming back, files done while
  hidden, opening a file from outside, start at sign-in, the icon after
  Explorer restarts. Not yet tried on one: the icon's right-click menu and
  quitting with unsaved work.

## 0.45.0

Any scanner at all: let it save into a folder, and ZPDF does the rest.

- **My scanner isn't listed…** on the Scan page. Every scanner can save
  its scans into a folder, with its own Scan button or the program that
  came with it. Tell ZPDF which folder, and each scan put there becomes a
  finished, searchable PDF in a "Done" folder inside it. It works with
  scanners ZPDF can't drive itself, such as ones that only have a TWAIN
  driver.
- **Pictures too.** A watch folder can now take the picture files scanners
  write (JPEG, PNG, BMP, and TIFF with one or many pages), not only PDFs.
  Each becomes a PDF at the scan's own size first.
- **Pages scanned together become one document.** For a scanner that
  saves a file per page: the files of one stack, arriving within a few
  seconds of each other, make one PDF, in the order they're named. ZPDF
  waits until nothing new has come before it puts them together.
- A file among them that isn't a picture is left out and said by name; the
  pages around it still make their document. "Together" goes by when the
  files came into the folder, so scans copied in by hand group the same
  way as ones a scanner writes.
- Both are also options of any watch folder under Settings → Watch folders
  (off unless you tick them, so folders you already watch behave as
  before).
- Watching still happens only while ZPDF is open; running in the
  background from the tray is the next step on the plan.

## 0.44.0

Scan from a network scanner with no driver.

- **Network scanners (AirScan).** The Scan page now also finds scanners
  and multifunction printers on your network that offer driverless
  scanning (AirScan, also called eSCL or Mopria Scan: most network devices
  of the last ten years). They're listed next to the scanners Windows
  knows, marked "(network)", and scan the same way: the glass or every
  page in the feeder, greyscale, colour or black and white.
- **Both sides of each sheet**, for a network scanner whose feeder turns
  the page.
- **Add a network scanner…** by its address (for example 192.168.1.40),
  for networks where the search finds nothing. It's remembered; **Forget
  this one** takes it off the list.
- Scanning no longer needs Windows' own scanner support to be working: the
  Scanner choice stays available, and when nothing is found ZPDF says why
  scanners with a Windows driver can't be used, if they can't.
- What goes wrong is said plainly: the feeder is empty, paper is jammed,
  the cover is open, the scanner is busy or didn't answer.
- `pdfm scan` lists and uses network scanners too; `--add ADDRESS`
  remembers one, `--duplex` scans both sides.
- Everything stays on your network: ZPDF asks the network which scanners
  are there only when you open the Scan page, and talks only to the
  scanner you choose. Settings → Privacy → When ZPDF goes online lists it.
- Not tried on a real scanner yet: it's written to the published protocol
  and tested against a simulated device.

## 0.43.0

A quantity schedule (takeoff) from what you measured on a drawing.

- **Quantities from a drawing** (under Convert, and `pdfm quantities
  plan.pdf`): one table of everything measured in a PDF, as an Excel
  workbook or a CSV file. It lists the dimension lines you placed, the
  measurements you put in the PDF, and the measurement annotations other
  programs save (Acrobat, Bluebeam and the like): sheet, kind, group, name,
  quantity, unit, an area's perimeter, the scale, the colour, who placed it
  and when.
- **Totals per group**: "Walls: 126.33 ft", "Flooring: 84.2 m²", the count
  of outlets. In the workbook they're on their own sheet, and every number
  is a number with its unit in the next column, so you can sum and price
  them.
- Each quantity is worked out again from the annotation's own points and
  scale, not copied from its words. A measurement without any scale is
  listed with its words and no number.
- In the reader, the **Measurements** panel's CSV button now saves this
  schedule, and there's an **Excel** button beside it. Both include the
  measurements still only in your list and what's already in the document,
  unsaved changes too.
- An area's cut-outs are now kept in the PDF when measurements are put into
  it, so the area can be worked out again later.
- The scale ZPDF writes with a dimension or measurement now follows the PDF
  standard exactly (the factors for distances and areas), so other programs
  read the same lengths from it. Files from earlier versions are still read
  correctly.

## 0.42.0

What ZPDF leaves on your computer, and a plain list of when it goes online.

- **Settings → Privacy.** *Remember the files I open* is the Recent list,
  where you were in each file, what ZPDF read from it, and the text kept by
  Search a folder. It says how much is kept now. Turn it off and none of it
  is kept from one use to the next.
- **Clear history** empties all of that in one click. Measurements and
  drawing scales you set are your work, not history, and stay.
- **Working files** no longer go into the shared temporary folder. Each
  running copy of ZPDF has its own folder inside ZPDF's data folder; it's
  deleted when ZPDF closes, and what a crash left behind is removed at the
  next start.
- **When ZPDF goes online**: the list is in Settings. ZPDF has no
  telemetry; it connects only to check for a new version (with a switch),
  to download an update or an OCR language when you ask, for a timestamp
  when you sign with a timestamp server, for a web address you turn into a
  PDF, and when you click a link.
- `pdfm privacy` shows the same and takes `--clear-history` and
  `--remember off`.
- **Open with Digital ID** given a mixed list now leaves out the files that
  aren't protected for people (and says so) instead of stopping. A page
  preview of such a file says what it is, not "unknown encryption method".
  A message that starts with a file's name keeps the name as it's written.

## 0.41.0

Protect a PDF for people, not with a password.

- **Encrypt for people** (under Protect): choose the certificates of the
  people who may open the file, and only they can, each with their own
  Digital ID. There's no password to send along, to forget or to be
  guessed. A certificate is the public part of someone's Digital ID: a
  .cer file they can give to anyone. Add your own too (your .cer, or your
  Digital ID with its password), or you won't be able to open the result
  yourself. Acrobat opens these files as well ("certificate security").
- **Open with Digital ID**: a PDF protected this way opens with your
  Digital ID (.pfx or .p12). You get an unprotected copy to read and work
  on; the protected file stays as it is. In the reader, such a file is no
  longer called damaged: it says what it is and offers **Open with my
  Digital ID**; the copy opens in a new tab and is kept only if you save
  it.
- ZPDF says plainly when a certificate can't be used: it has expired, or
  it's for signing only (many Digital IDs have a second certificate for
  protecting files). An ID the file wasn't protected for is refused in
  words: "wasn't protected for Eve Other".
- Every other tool, given such a file, says it's protected for particular
  people and how to open it, instead of failing or trying to repair it.
- **How long a signature stays checkable** is now said with each
  signature in Check signatures: one signed with a timestamp server stays
  checkable after the signer's certificate expires; one without says the
  date after which other programs may stop accepting it.
- Command line: `pdfm encrypt-for doc.pdf --cert ann.cer --cert bob.cer`
  and `pdfm open-with-id doc.pdf --id me.pfx`.
- Not yet: seeing who a file was protected for before opening it, limits
  on printing or copying per person, and signatures that carry their own
  proof of validity for the long term (they need the certificate's issuer
  to be reachable when signing).

## 0.40.0

Stronger protection of your own documents.

- **How strong is that password?** Add password now says so while you
  type: Very weak, Weak, Fair, Good or Strong, with a short reason ("one
  of the most common passwords", "a single word with numbers after it").
  It's an estimate worked out on this computer; nothing is sent anywhere.
  A weak password is still accepted: the choice stays yours. The command
  line says it too.
- **Old, weak encryption is named and upgraded.** PDFs protected years
  ago, or by old programs, use RC4, which no longer protects: the 40-bit
  kind is broken in minutes whatever the password. ZPDF shows "weak
  protection" for such a file (even before its password is typed) and
  offers **Protect it better** (Upgrade protection, under Protect). That
  writes the same file with AES-256, with the same password and the same
  limits on printing, copying and changes. Give the permissions password
  if the file has one, so it's kept as well; with only the password to
  open, the limits stay but their old password no longer lifts them.
- **After Black out, ZPDF checks the result** and says what it found:
  either that nothing redacted is left in the page text, the document's
  details, bookmarks, form values, comments, attached files or the file's
  inner data, that nothing is left under the boxes and that the file
  keeps no earlier version; or, if a redacted word is still somewhere
  (the title, an attachment's name or contents), exactly where, and what
  takes it out.
- **Make safe and signed files.** Taking parts out of a digitally signed
  PDF changes it, so the signature no longer verifies on the safe copy.
  ZPDF now says so, before (in the suggestion) and after (in the result),
  and reminds you that the original is untouched and still verifies. A
  signed file with nothing to take out is copied byte for byte, so its
  signature stays valid.
- **The app window no longer offers to save passwords or remember form
  entries.** Typing a PDF's password brought up the browser's "Save your
  password?" box, and a saved one would have been kept in the app's
  profile. Version 0.22.1 had turned this on for password managers; it is
  off again, together with the remembering of form entries. Keep PDF
  passwords in your password manager yourself.
- `pdfm make-safe --check` and `pdfm upgrade-protection --check` exit
  with code 2 when a file could do harm or is weakly protected, for
  scripts.
- A reader tab is announced as "unsaved" only when it is.
- Still to come in this part of the plan: encrypting for people's
  certificates instead of a password, and signatures with a trusted
  timestamp that stay checkable for years.

## 0.39.0

Safer opening of PDFs you didn't make.

- **ZPDF says what a PDF could do.** When a file is opened, the file panel
  shows a warning chip if it has:
  - scripts, or actions that start a program;
  - attached files that can run (programs, scripts, Office files with
    macros);
  - a form that sends what you type to an internet address;
  - a web address that other programs open as soon as the file opens;
  - links that show one address and go to another;
  - pointers at other files.
  Hover the chip for the details. ZPDF itself never runs a PDF's scripts
  or actions; the warning is about what other programs would do with the
  file and what you might click.
- **Make safe** (suggested first for such a file, and under Protect):
  takes those parts out and keeps the rest: pages, text, comments, forms
  with their own totals and number formats, attachments that can't run.
  It says what it took out. Links that mislead stay, since there's nothing
  to put in their place; see the next point.
- **Links show where they really go.** Clicking a link that leaves the
  document asks first and shows the real address, with the site's name in
  bold, whatever the words on the page say. It also says when the address
  isn't protected (http) or the site's name looks unusual. Turn the asking
  off in the dialog or in the reader's More menu (Ask before opening web
  links). Only web, mail and phone links are opened at all.
- **Saving attachments** (Extract pictures & files) warns about the ones
  that can run on your computer.
- A form's totals and formats made here or in Acrobat aren't counted as
  scripts to fear, and Make safe keeps them working.
- **Fixed: a PDF's own scripts could run in the reader.** The part of the
  reader that makes form totals and number formats work also ran scripts
  kept with the document, its pages or its fields, in a closed sandbox: a
  script could show a message box when the file opened, though it could
  not reach files or programs. Now only a form's own format and total
  functions run, and nothing else in a PDF does. A script dressed up as
  one of those functions (hidden in its arguments) is treated as a script:
  not run, reported, and taken out by Make safe.
- **Fixed: what you typed in one PDF's form was offered in another's.** The
  app window remembered form entries and suggested them in fields of the
  same name in other PDFs. The reader's form fields no longer use that
  memory.
- Command line: `pdfm make-safe file.pdf`, and `--check` to only list what
  the file can do.
- *Remove hidden data* is unchanged: it's for what you send out (details,
  all scripts, all attachments); Make safe is for what you receive.

## 0.38.0

Markups for drawings, in the reader's Annotate bar.

- **Shapes** has a new group, *For drawings*:
  - **Cloud, any shape:** click the corners of what changed; double-click
    or press Enter to close it. The revision cloud follows the outline you
    clicked. (The dragged, rectangular Cloud is still there.)
  - **Line with corners** and **Arrow with corners:** click each point,
    double-click or Enter to finish.
  - **Dimension:** drag from one end to the other. The ends snap to the
    drawing's lines, as measuring does (Alt: no snapping), and the line
    carries the real length from the sheet's scale, with an arrowhead at
    each end. Without a scale it says the length in inches on paper.
  - **Callout:** drag from what you're pointing at to where the words go,
    then type them. They sit in a box with a pointer.
  While drawing click by click, Backspace goes back one point, Esc gives
  up, and Shift keeps a line at a multiple of 45°.
- **Stamps** has a *Drawing review* group: Approved as noted, Revise and
  resubmit, Rejected, For information, Not for construction, with your
  name and the date like the others.
- All of these are standard PDF annotations (a cloudy polygon, a polyline,
  a callout, a dimension line with its measure), so Acrobat, Bluebeam and
  other readers show them and list them as comments. They can be deleted
  from the Comments tab and undone like other markups.
- Words in callouts and dimensions read upright on pages that are turned.
- Not yet: moving or reshaping a markup after it's placed (delete it and
  draw it again), and your own stamps with a colour.

## 0.37.0

The fields a form already has can be changed.

- **Add form fields** used to show a form's own fields striped, to look
  at only. Click one now to **move** it, **resize** it, **rename** it,
  make it **required**, or **delete** it; a text box can be switched
  between one line and several, and a dropdown's choices can be set. New
  fields are added in the same run.
- A renamed field stays unique ("Total" beside another Total becomes
  "Total 2"), and a total that added it up follows the new name. A deleted
  field is taken out of the totals that used it, and the result says so.
- Deleting is only marked until you press Run: the field turns red, and
  its ↶ keeps it after all. It says first when the field is filled in,
  signed, or used by a total.
- A changed field has a ↶ too, which puts it back as it is in the file.
- **Start over** now also clears the fields and boxes drawn on the pages.
- It works on forms from other programs too: a field shown in several
  places (each place moves by itself; the name is shared), names in a tree
  ("person.name"), settings kept on a parent. A resized field is drawn
  again at its new size with its own border and background.
- Changing the fields of a signed file makes its signature show as no
  longer valid; the result says so.
- With several files chosen, their own fields are only shown, as before:
  what's drawn goes on each file, and their fields differ.
- Command line: `pdfm form doc.pdf --edit changes.json`.
- Not yet: changing a field's type (other than text one line/several),
  moving a field to another page, the format and total of a field the
  form already has. An XFA form (Adobe LiveCycle) can't be changed.

## 0.36.0

Make searchable (OCR) reads pages it used to pass over.

- **A scan with an unreadable text layer is read again.** Some scans come
  with a text layer of signs and broken letters, left by an older program.
  ZPDF took such a page for one that already had its text and skipped it.
  It now takes the rubbish layer out and reads the page, without touching
  the page's picture. A layer that reads well is left alone, as before.
- **Scanned pictures on pages of real text are read too:** a figure, a
  pasted screenshot, or a scan with a stamp or page number typed over it.
  The words found are added over the picture; the page's own words are
  kept once. Small pictures (logos, icons) are passed over, and a photo
  adds nothing: a stray mark read in it (a horizon taken for a dash) isn't
  counted as words.
- It says what it did for each such page ("page 3: its text layer was
  unreadable and has been replaced", "page 5: read the text in 2
  pictures").
- Files with many large pictures take longer than before, since each is
  now looked into. This is the built-in engine; the Tesseract engine works
  as it did.

## 0.35.0

A setup window in place of the console.

- **Install ZPDF.cmd now opens a ZPDF Setup window**, in the app's own
  look (light and dark). It says what will be installed and where, with a
  tick box for each choice: the desktop shortcut, "Open with" for PDFs, the
  right-click menu in File Explorer, and Tesseract with Ghostscript.
- **Each step shows as it runs** (Python, ZPDF and its packages, shortcuts
  and menus, the two programs if asked for) with a progress bar, what it is
  doing now, and the full details on request. You can keep using the PC,
  and closing the window doesn't stop the installation.
- **A clear end:** "ZPDF is installed", where to find it, what became of
  Tesseract and Ghostscript, and an **Open ZPDF** button. When something
  goes wrong it says what, at which step, with **Try again** and **Copy
  details**.
- Updating an installed copy says so ("Update ZPDF") and keeps your
  settings.
- Tesseract and Ghostscript are now a box to tick (not ticked to begin
  with); the console asked at the end, with yes as the answer to Enter.
- Everything works from the keyboard, and is read out by a screen reader
  as it progresses.
- The console still does it all with `Install ZPDF.cmd -Console`, in
  automated runs, and where Microsoft Edge isn't there to draw the window;
  its steps are now numbered.

## 0.34.1

- **A word's own hyphen at a line end no longer leaves the old words in
  the file.** When a rewritten paragraph put "well-" at the end of a
  line, ZPDF's check of its own result misread that hyphen, took the
  change for a failed one and made it again the old way: the old words
  covered, and still found by Find and Copy. The check now reads a
  line-end hyphen as the hyphen it is.
- When old words do have to be covered (they stay in the file
  underneath), the reader now says so after the change, and points to
  Redact for removing text for good.

## 0.34.0

Rewritten paragraphs are set better, and keep more of what they had.

- **Lines are broken looking at the whole paragraph**, not one line at a
  time: never more lines than before, no lone short word left on the last
  line when the lines above can spare one, and in justified text the gaps
  between words stretch less and more evenly.
- **Justified paragraphs divide long words at line ends** (English, by
  the standard hyphenation patterns), which evens the gaps further and
  can save a line (a word's first part is never left alone on a line to
  do it). A word with a hyphen of its own breaks after it; the
  paragraph's last word is never divided; a file marked as another
  language is left whole. Left-aligned text is only divided where a word
  is wider than its column.
- **No old words left underneath in Word's files.** A paragraph whose
  words are in several tags (a link, a run-in heading or each line has
  its own, as Word makes them) was covered and drawn on top, so Copy and
  Find gave the old words as well as the new. The old words are now taken
  out, and each new line is written into the tag of the line it replaces.
  The same for one changed line.
- **A font, size, bold, italic or colour chosen for the whole paragraph
  goes on top of the words' own styles** instead of replacing them: a new
  font keeps bold words bold and italic words italic, and a new colour
  changes the paragraph's main colour only (a red word stays red). The
  editor shows a picked colour on the plain words at once.
- **Highlights, underlines and strike-outs follow their words**, as links
  do: across two lines when the words now wrap, and gone when their words
  are deleted.
- **Footnote marks and subscripts stay above and below the line** (the
  small 2 of a footnote, the 2 of H2O); before, they came back on the
  baseline, and a raised mark could split its paragraph in two.

## 0.33.0

Rewriting a paragraph keeps each word's own style.

- **Bold, italic and coloured words stay as they are.** When you rewrite a
  paragraph in the reader (Edit text, Shift+click a line), words that were
  bold, italic or in a colour keep that look when the paragraph is set
  again; before, the whole paragraph took the look of its first word. A
  changed word keeps the style of the word it replaced, and new words take
  the style of the word before them, as in a word processor.
- **The paragraph editor shows the styles**, and **Ctrl+B** and **Ctrl+I**
  (or the B and I buttons) make just the chosen words bold or italic, in
  that face of their own font. With no words chosen in a paragraph of one
  style, they change the whole paragraph, as before. Pasting is plain text.
- **Links follow their words.** A link over words of a rewritten paragraph
  moves with them; when its words now run over two lines the link covers
  both, and a link whose words were all deleted is removed.
- **Paragraphs set without a gap between them** (as Word does by default
  in some styles) are told apart: Shift+click takes the one you clicked,
  not both as one.
- **Shift+click opens the paragraph** also when there's a caret or a
  selection on the page; before, it could select text instead.
- **No boxes where the spaces were.** In files whose fonts hold only the
  letters used (Word's), a rewritten line or paragraph could show a small
  box for every space: Word's fonts can list their "no such letter" box
  as a space beside the real one, and ZPDF wrote the box. It now writes
  the real space, and only in a font the page already draws spaces with;
  otherwise the words are set apart as the page's own are.
- A paragraph that starts with a bold word ("Note: ...") opens in the
  editor in the look of its main words, and a paragraph rewritten once
  shows its styles again when it's edited a second time.
- A paragraph in one style is written exactly as in 0.32.

## 0.32.0

Drawings with layers. CAD programs export each drawing layer as a PDF
layer (optional content); ZPDF now shows them, prints with them and can
flatten them.

- **Layers tab in the reader.** For a PDF with layers, a **Layers** tab
  beside Pages, Bookmarks and Comments lists them in the file's order,
  nested as the file nests them (a named group's layers indented under its
  heading), each with a box to show or hide it, and
  **Show all** / **Hide all**. Locked layers can't be switched; in a radio
  group one layer stays on. The pages and thumbnails redraw at once, and
  each tab keeps its own choice when you switch tabs.
- **Measuring follows the layers.** Snapping uses only the lines of the
  layers shown, so a hidden dimension layer no longer pulls points off the
  walls. A hidden layer's words can't be selected either, and hiding a
  layer clears a selection on the page.
- **Printing follows the layers.** Print prints the layers shown.
- **Save layer visibility** makes the file open with the layers as they
  are now, in ZPDF and in Acrobat; it's a change like any other, with Undo.
- **Flatten layers** (in the reader's Layers tab, as a tool under Improve,
  and `pdfm flatten-layers`): the layers shown become part of the page,
  the hidden layers' lines, text and pictures are removed from the file,
  and the layers go, for sending a clean set.
- The page previews of a tool no longer stumble when the file is taken
  away while they load.
- Web page to PDF tries once more with a fresh browser when the browser stalls
  while starting, instead of failing after two minutes.

## 0.31.0

Mostly behind the scenes: groundwork for keeping ZPDF and what it installs
safe. The app works as before.

- **Packages checked against their hashes.** When a release carries a
  list of ZPDF's packages pinned with their hashes, the installer installs
  exactly those, and stops if a file doesn't match its hash, so a package
  replaced on PyPI can't slip in. Without the list, or on a Python other
  than the one it was made for, it installs as before. The list is made on
  Windows by `packaging/lock.py`, or by a workflow on GitHub.
- **Reporting a security problem.** `SECURITY.md` says how to report one
  privately, through GitHub, what counts, and that fixes go into the latest
  release.
- **The name and the licence.** Every source file now starts with a
  copyright line, and a test makes sure new ones do too. `TRADEMARKS.md`
  says the ZPDF name and icon are for this software only, not for other
  software or changed copies, and the README says how copies that break
  the licence are reported to GitHub.
- **Checks that run by themselves on GitHub:** Dependabot proposes
  updates to ZPDF's packages and to the workflows' actions each week;
  CodeQL scans ZPDF's Python and JavaScript for security mistakes; and
  `pip-audit` checks ZPDF's packages for known vulnerabilities each week.
- Switching tools quickly while a page preview was loading for the first time
  could leave an error behind; it no longer does.

## 0.30.0


Two ways to get work done without opening the tools first.

- **Right-click actions in File Explorer.** Right-click PDFs for a
  **ZPDF** submenu: **Combine in ZPDF**, **Make searchable (OCR)**, **Make
  smaller** and **Open in ZPDF**; right-click pictures (JPG, PNG, TIFF) for
  **Make a PDF with ZPDF**. Select several files and choose the action
  once: they all go to the one ZPDF window, as one job. The result opens as
  a new tab that isn't saved yet, and Save asks where, starting in the
  files' folder. Combine puts the files in name order ("Scan 2" before
  "Scan 10"). On Windows 11 the actions are under *Show more options*.
  The installer adds them for you only (`-NoContextMenu` leaves them out),
  uninstalling takes them away, and **Settings → Show ZPDF in the
  right-click menu** turns them off and on.
- **Watch folders in the app.** **Settings → Watch folders**: add a
  folder, choose what to do with the PDFs put in it (Make searchable, Make
  smaller, Archive as PDF/A, or a saved recipe), where the results go (a
  Done folder inside it, or next to the original with " (searchable)" and
  the like on the name) and whether the originals stay or move to an
  Originals folder. It runs while ZPDF is open, with the same engine as
  `pdfm watch`: each file is done once, also after a restart, a file still
  downloading or being copied is left until it's complete, and a note says
  when a file is done or why it couldn't be. Pause, resume or remove a
  folder from its line in Settings.
- `pdfm watch` leaves alone files still being downloaded (`.crdownload`,
  `.part` and the like beside them), Office lock files and hidden files.

Still to come: starting ZPDF with Windows, minimised, so watch folders run
without opening it.
- A file in a watch folder that is still open in another program waits and is done
  once it is closed; after a minute ZPDF says so once, instead of failing for good.
- The card for a right-click action stays 20 seconds after it finishes, and while
  you point at it.

## 0.29.0

Mostly behind the scenes: the reader now keeps each open document's state
in one place, and everything it shows about saving (the dot on a tab and
by the title, the Save button, closing a tab, Ctrl+S) follows from it, so
they can no longer disagree. The reader's code is also split into parts
(tabs, annotating, Sign, find, the text editor box, measuring). Things
that were wrong and are now right:

- **Undo after Black out** brought the words back, but Save still made a
  "(redacted)" copy and called itself "Save a redacted copy". It saves as
  usual again.
- **Undo after saving**: with annotations saved, turning, deleting or
  moving a page and then undoing it left the unsaved dot and a red Save,
  although the document was as saved.
- **Ctrl+S straight after saving** saved the file again (and offered Undo
  again) although nothing had changed; it now says "No changes to save",
  as the Save button already showed.
- **Undo of "Saved over"** put the file back, but a page change undone after
  that could show the document as saved when it wasn't.
- **Closing ZPDF or updating it** now warns about a tool's result that was
  never saved anywhere (its tab has the dot, and closing the tab already
  asked).
- **OCR with Tesseract, with both OCRmyPDF and the Tesseract program
  missing**, asked only for OCRmyPDF; it now names both, with where to get
  each. (The OCR tests also no longer depend on whether OCRmyPDF is
  installed on the computer running them.)
- **Redo after undoing a note** (or a shape, a stamp, a link, a text or
  page change): Ctrl+Z took it away, but Redo stayed off and Ctrl+Y did
  nothing. Redo now puts it back (with the dot), and Undo and Redo pick
  the same change whether from the buttons or the keys.
- **Ctrl+Z and Ctrl+Y with Select on** (for instance after Esc from Draw)
  did nothing, although the Undo and Redo buttons worked. They now do
  what the buttons do, with any tool on (not while typing in a box).
- **Closing ZPDF with the window's X** didn't warn about unsaved work (the
  warning only worked in a browser). It now asks "Close ZPDF? Your changes
  to … haven't been saved." with Yes and No (No keeps it open). Restarting
  after an update, which asks itself, doesn't ask again.
- **The unsaved dot while drawing** came only once the drawing was put
  down (Select or Esc), although Save turned red as soon as the stroke was
  drawn. The dot now shows with it.
- **The Measurements list** stayed open over the next tab after switching
  away from the measured one. It now goes with its document, and is there
  again on coming back.

## 0.28.0

Safety nets, mostly behind the scenes: checks that catch a kind of mistake
before it reaches a release.

- **When a program ZPDF can use isn't there** (Microsoft Word, LibreOffice,
  Edge or Chrome, Tesseract, Ghostscript, the built-in OCR engine, Windows
  Image Acquisition), each tool that uses it now either works another way
  or says what's missing and what to do, and the tests check every one:
  - Web page to PDF from a typed web address (no saved page added) stopped
    with "Something went wrong" before it printed anything. It prints the
    page now, and without a browser says to install Edge, Chrome or
    Chromium.
  - PDF to Word: "Microsoft Word only" without Word, and "Exact layout"
    without LibreOffice, say which converter to choose instead.
  - OCR without an engine, or with an engine that isn't installed, says to
    reinstall ZPDF or install Tesseract, instead of only a pip command; with
    Tesseract it names just what is missing (OCRmyPDF, the Tesseract
    program, or Ghostscript when OCRmyPDF wants it).
  - A program that can't start says so in words, not "[Errno 2] ...".
  - Office to PDF says which program converted the file (Word, LibreOffice
    or ZPDF itself), and says what to install when there's none.
  - Scan: without the piece of ZPDF that reaches Windows Image Acquisition,
    the Scanner choice says to reinstall ZPDF, and that photos still work.
- An import check: every part of ZPDF must load on its own, and two parts
  may not start depending on each other (a mistake that only shows when
  the app starts). Four such pairs were taken apart; five remain, listed in
  `tests/test_imports.py`.
- A weekly sweep on GitHub (`.github/workflows/sweep.yml`): every tool on a
  small made-up corpus of about 60 valid and damaged PDFs
  (`make_corpus.py --quick`), with the report kept for two weeks. It fails
  only on a crash, a hang or running out of memory, and never blocks a
  pull request.

## 0.27.0

A maturity pass: every tool was run on about 400 real-world and tricky
PDFs (pypdf's collection of sample files, documents made with LibreOffice,
Word and PowerPoint files, scans, and files damaged on purpose), and what
broke was fixed. Kinds of files that work better now:

- **Files cut short or with a broken index of objects** (a download that
  stopped, a file copied with the wrong line endings): each tool mends
  them first, as Repair does, and says so. Repair's own result now opens in
  every tool.
- **Very large pages** (posters, plans a metre or more across): Convert to
  images, PowerPoint, Word, the web page, Compare, Redact and Add form fields
  draw them with fewer pixels instead of running out of memory. A picture
  made this way still says how big the page is.
- **Pages whose crop box lies outside the page**: shown whole, as other
  viewers show them, instead of failing in PowerPoint, images, Compare,
  Trim margins, Clean up and previews.
- **A page count that is wrong in the file** (5 for one page, 0 or -1): put
  right in what every tool writes, and when signing; the reader shows such
  a file as damaged, with Repair, instead of an empty window.
- **Document details that are really another part of the file**: Sanitize
  and Document details no longer remove the pages along with the title.
- OCR with Tesseract keeps form fields, and a portfolio keeps its own
  pages: OCRmyPDF's PDF/A step (through Ghostscript) dropped the fields and
  printed the attached files instead. OCR now writes a plain PDF; PDF/A
  is its own tool.
- To Excel: a table with a lone dash or currency sign in a cell (common in
  financial reports) no longer stops it.
- To Word: control characters in a PDF's title or links no longer make a
  document Word refuses to open.
- Word, the web page, Accessibility tags and Excel: a page the table reader
  can't parse no longer stops them; Word and the web page convert the text
  without the tables.
- Sign: a page tree pyHanko trips over is signed on a mended copy (a page
  without its type), or refused in plain words.
- The PDF/A check and conversion read pages with small pictures written
  into the page itself (inline images).
- Compress and Colour cope with a picture in a compression they don't know.
- A page turned by an angle that isn't a quarter turn counts as not turned,
  as viewers show it (Sign stopped on it).
- Redact: a page of small print with thousands of matches takes seconds,
  not minutes.
- Copy text says when a file has no text (and points to OCR) instead of
  giving an empty text file; Remove password says when a file has none.
- For checking: `tests/sweep` makes the corpus and runs the sweep (see
  Tests in the README).
- Web page to PDF can no longer stall for two minutes when the browser writes a
  lot of warnings while it prints, or when it crashed and left its lock behind.

## 0.26.0

Scan: paper to a searchable PDF, in one place.

- **Scan paper** on the start screen (and Scan under Convert, or in the
  search box) opens a page of its own. The pages come from a scanner or
  from photos taken with a phone.
- On Windows, ZPDF lists the scanners Windows knows and scans from them
  through Windows Image Acquisition, which comes with Windows: no other
  program, and no PowerShell, so it works with Smart App Control. Colour,
  greyscale or black and white; 150, 200 or 300 dpi (300 greyscale to
  start with); the glass, one page each press of "Scan another page", or
  every page in the document feeder, arriving one by one. An empty
  feeder, a busy, offline or jammed scanner are said in plain words, and
  Cancel stops between pages and keeps the pages scanned so far. Where
  scanning can't work (not Windows, or no Windows Image Acquisition) the
  Scanner choice is off and says why; Photos works everywhere.
- Photos: the page's four edges are found in each photo and the page is
  flattened, cropped and straightened. A clean look evens out shadows
  and makes the paper white and the ink dark; "Keep colours" keeps
  coloured ink and stamps, "As taken" changes nothing. When the edges
  aren't clear, the whole photo is kept (only straightened), and its
  page says so.
- The pages gather in a strip as they arrive: drag them into another
  order (or Alt+arrow keys), turn them, take them out (with Undo), or scan
  one again.
- Make PDF straightens crooked pages, takes out blank ones, turns
  sideways pages upright, reads the text (the built-in OCR engine, or
  Tesseract), sizes each page from the scan's resolution (photos go on
  A4 or Letter, whichever fits their shape), compresses it as Compress
  does scans, and opens it in the reader as a new tab, not saved yet.
- From the command line: `pdfm scan` (with `--list`, `--scanner`,
  `--feeder`, `--mode`, `--dpi`) and `pdfm photos-to-pdf`.

## 0.25.0

A design pass: the same look, made consistent. The tools work as before.

- One set of type sizes everywhere, in the app and the reader: six, from
  12px to 24px. The small labels, keys and file facts that were 11px are
  12px now, easier to read, and the labels in capitals share one spacing.
  The rail's buttons are a little wider for their labels.
- One set of corners and shadows. The odd ones (a corner of 6, 10 or 12
  pixels here and there, a shadow made up on the spot) use the shared ones.
- What a search found shows in a plain banner; green is kept for a job
  done. A folder tool's preview, which hasn't changed anything yet, is
  plain too.
- A tool's description is about 70 letters a line instead of 95.
- Redact: Match upper/lower case and Whole words only sit beside the words
  they apply to, and the kinds of numbers to black out have a row of their
  own.
- After Esc closes a group of tools, the rail button under the pointer no
  longer looks like a second current group.

## 0.24.4

Small fixes. The look is the same.

- With Select, a single click on a signature or a drawing picks it, ready
  to move, resize or delete, also after you switch to another tab and
  back. (Before, it took a double-click.) Esc after picking one goes back
  to Select instead of leaving its tool on. Links, form fields and
  selecting text work as before.
- Switching tabs while a long file is still being laid out can't leave an
  error behind any more.
- Signing no longer waits several seconds before the signature appears
  when the reader is slow to switch to the picture tool.
- The automatic checks run on current versions of GitHub's actions.

## 0.24.3

Two small things from a check of 0.24.2 on Windows.

- A file you have already signed with Sign (a signature, drawing or typed
  name on its signature line) is no longer offered "Sign it" again.
- A selected picture or signature has handles at its corners only. The
  side handles squashed it out of shape, and on a small signature they
  covered the middle, where a press should move it.

## 0.24.2

Small fixes after a check of 0.24.1 on Windows. The look is the same.

- A signature put on its line stays drawn there when you sign again and
  the new one is selected, and when you zoom or turn the page. It is now
  made where it goes and at its size, instead of being made in the middle
  of the page and moved there.
- After signing, Select and Esc turn the picture tool off again.
- Signatures, drawings and other annotations added with the annotate
  tools and not saved yet can still be picked, moved, resized and deleted after you
  switch to another tab and back: the tool you were using comes back with
  the tab. The tab still shows it isn't saved, and Save writes each one
  once. (Undo can't take back what was done before the switch; delete it
  instead.)
- With Select, double-clicking a signature picks it, ready to move or
  delete.
- In the Sign dialog the name box has the focus as soon as it opens, and
  no longer offers saved names to fill in, so typing straight away keeps
  every letter.

## 0.24.1

Small fixes after a check of 0.24.0 on Windows. The look is the same.

- "Sign it" puts your signature on the file's signature line: at the
  start of the line, standing on it, about as tall as handwriting next to
  the label and never longer than the line. It still moves and resizes
  like any signature. Sign without a known line places it about 2 inches
  wide in the middle of what you see, no longer large across the page.
- Undoing your only change (or every change since the last save) takes
  away the unsaved dot and quiets Save again; Redo brings them back.
- Opening the find bar while annotating, then closing it, brings the
  annotate bar back with its tool, and the file panel stays aside. The
  same the other way round.
- In the keyboard shortcuts list, the descriptions start at the same
  place in every section.
- The delete button on a selected picture or signature shows its icon
  in the button again, not far below it.
- The corner handles of a selected picture, signature or note are larger
  and easier to catch with the mouse.
- "Sign it" straight after opening a file also finds the line (the first
  time, or in a window that had been minimized, it could put the
  signature in the middle of the view instead).
- "Use saved signature" places it at the same moderate size as a new one,
  not about 5 inches wide.
- Pressing R straight after clicking another tab turns that tab, not the
  one you left.
- Picking a font in a text edit takes its normal width: "DejaVu Sans"
  bold could come out as DejaVu Sans Condensed bold.
- Turning a page just after switching tabs turns it in the tab you
  switched to, and no longer logs an error. Page changes asked for while
  a tab is still being shown wait for it, instead of being made from the
  other tab's pages.

## 0.24.0

Sign means signing, a damaged file has a way out, and the page gets more
room, after a second review of the interface and a check on Windows. The
look is the same.

- Sign, everywhere, is your own signature: drawn, typed or a picture of
  it, placed on the page. The file panel's Sign and its "Sign it"
  suggestion open that, no longer the certificate form. Signing with a
  certificate (.pfx or .p12) is now called Digital ID, in the tool list,
  the annotate bar's More tools and Ctrl+K.
- "Sign it" is also suggested for a file with a printed place to sign: a
  "Signature" or "Sign here" line on one of its first pages.
- A file the reader can't show no longer flashes a message and leaves an
  empty reader. Its name stays where the pages would be, with "ZPDF can't
  show this file — it may be damaged.", Try to repair it (the repaired copy
  opens in a new tab, not saved yet), Remove from Recent and Close. Recent
  says "can't be opened" in red until the file changes, and a file that
  wouldn't open no longer jumps to the top of Recent.
- While the annotate bar or the find bar is open, the file panel steps
  aside so the page has the room, and comes back when they close (open it
  by hand meanwhile and it stays). Find and annotate are one row at a
  time. The note box and the text look bar stay in sight instead of
  running under the panel or the bars, and a tool's tip goes away with the
  tool.
- With one document open, the dot for unsaved changes is beside its name
  too. Ctrl+S while typing a note adds the note, then saves.
- After blacking out areas in the reader, Save writes a copy beside the
  original, "name (redacted).pdf". Replace original is there too, and asks
  first, since the original text can't be recovered. The reader's button
  says "Black out 3 areas", like the Redact page.
- Closing a tab with unsaved changes offers Save as well as Close without
  saving.
- Files kept when you switch tools are said: "2 files kept from Compress
  · Clear". The same file is never in the list twice. Redact says "Choose
  what to black out" and waits until you have; an error after a run
  starts with a capital and shows by the Run button too.
- Make it smaller is no longer suggested for a file Compress just made, or
  for one that is already small for its pages.
- Search PDFs is called Search a folder everywhere. Its results head each
  folder by the part below the folder you searched, and a copy elsewhere
  names the other copy and its folder. What you typed is still there when
  you come back to it, until ZPDF is closed.
- Tool descriptions in the rail's lists take two lines instead of being
  cut off.
- Ctrl+K knows other words: shrink, join, combine, lock, protect, unlock,
  sign. "Keyboard shortcuts" there, or ?, lists the keys ZPDF answers to.
- File names are set in Source Serif 4, which is wider and easier to read
  than before; its 1 no longer looks like l.

## 0.23.0

Clearer about saving, and easier to find your way, after a review of the
whole interface. The look is the same.

- After a tool runs in the reader's file panel, its message has Save… (the
  folder of the original is offered first), then Show in folder. A tab
  that isn't saved anywhere yet has a dot.
- Saving over a file (Ctrl+S) can be undone for 10 seconds: "Saved over
  report.pdf — Undo" puts back what the file held. (Not for files over
  64 MB.)
- Questions come up in ZPDF's own window, with buttons that say what they
  do: "Replace file", "Save as a copy", "Cancel". Cancel and Escape never
  change anything. This replaces the browser's plain boxes everywhere.
- Save is red, like Run: the one main button. Once there is a result to
  save, Run steps back.
- The annotate bar keeps its words in ordinary windows: Highlight, Note,
  Add text, Draw, Sign and Save. The rest (Underline, Strike out, Shapes,
  Stamp, Add picture, Edit text, Edit pictures, Links, Digital ID,
  Redact) are under More tools, which shows the one in use. "Picture" is
  now "Add picture" and "Pictures" "Edit pictures".
- Single keys while the annotate bar is open: H highlight, C note, A add
  text, D draw, S sign (press again to put the tool down). They are in
  each button's tooltip and in Ctrl+K.
- The rail is grouped by what you want to do: Read, Pages, Improve,
  Convert, Protect. Improve has Compress, Make searchable (OCR), Repair,
  Clean up scans, Convert colours, Flatten and the accessibility tools.
  The folder tools (Search PDFs, Organize, Rename, Find duplicates) and
  Recipes are on the start screen under "Start from several files" and
  its More, and under All. A long tool list shows that it scrolls.
- Search PDFs: once results come, the form folds into one line ("how much
  do I owe" in Documents · Edit) and the results sit under the title,
  grouped by folder, with only the matching words marked. The marks are
  easy to read in dark mode too.
- One or two files on a tool page show as a compact strip instead of a
  large, mostly empty card.
- "can't be read" is shown in red on the start screen and in the file
  panel.
- Redact's button says "Black out" ("Black out 3 matches" once they're
  found), Delete pages' "Delete pages", Remove hidden data's and
  Flatten's their own name, instead of Run.
- When a file couldn't be opened and was left out, the result says so by
  name. The command palette has one Redact, and "Redact this document" in
  the reader.

## 0.22.1

Easier to use with the keyboard and easier to see, after a review against
common accessibility guidelines. The look is unchanged.

- Text boxes and lists have borders you can see, and whatever has the
  keyboard's focus shows a clear outline, including search results and
  menus. The bar with Run at the bottom of a tool no longer hides it.
- The annotate toolbar fits the window, with Save and Close always in
  view; the Settings dialog keeps its buttons on screen in a small window.
- After searching a folder, the results come into view.
- A PDF that can't be opened is said to be damaged, in plain words, with
  a way to Repair it; it no longer counts as ready to run.
- "Skip to main content" for the keyboard; Escape closes the annotate
  bar and puts the focus back where it was after the find bar and
  password box; small buttons are easier to hit.
- Removing a file from Recent can be undone; such messages stay at least
  10 seconds, longer while the pointer is on them. The password box has a
  label and Show/Hide, and ZPDF offers to remember a PDF's password and
  fill it in next time. A missing setting is pointed out next to the field.
- "Drop files here" can be reached and opened with the keyboard.
- Windows' high contrast mode shows which tool, tab and document are
  active, and lists keep their arrows.
- The "looks like a form" suggestion no longer appears for cover pages
  with drawn artwork, or for boxes inside photos and screenshots.
- Opening a file that is already open switches to it.

## 0.22.0

- Editing text really replaces it. The old words are taken out of the
  page and the new ones written in their place, instead of being painted
  over: search finds what you wrote and not what was there, gradients,
  highlights and underlines behind the words survive, outlined and
  see-through text keeps its look, and a right-aligned number keeps its
  right edge. A change to one line changes that line only. Letters the
  document's font lacks use a matching font (serif for serif), and any
  that no font can draw are named. Every edit is checked afterwards; one
  that can't be done safely in place falls back to the old way and says
  so.
- PDF to Word follows designed pages better: a pull quote or picture
  inside a column no longer splits the columns around it, footnote marks,
  superscripts and subscripts (1st, m², CO₂) stay in their sentence, the
  labels of charts and diagrams come out as tidy lines of text, numbered
  headings are told from numbered clauses, and Chinese, Japanese and
  Korean lines join without stray spaces.
- OCR reads three-column pages column by column, keeps the rows of a
  table on a crooked scan together, keeps the spaces between words on
  grey paper, puts back spaces where Chinese meets English, and no longer
  reads the blanks of a form as text.
- The reader opens files faster (a 27 MB scan shows its first page in
  about half the time) and big files are read in pieces while the first
  page is drawn. Page thumbnails are made only when the Pages panel is
  open, and only for the pages in view. Opening a file no longer sends
  it back to ZPDF's own server for checks.
- Enter presses the main button of a reader dialog: it used to press the
  first, which cancelled the password prompt and deleted a link in the
  link editor. Enter after typing a password now opens the file.
- A big file that is moved, deleted or changed by another program while
  it is open no longer stops the reader: ZPDF says what happened and the
  tab can be closed.

## 0.21.0

- Search a folder by meaning. Ask "how much do I owe" and Search PDFs
  finds the page that says "balance due": pages are ranked by what they
  are about as well as by the words they share with your question, the
  closest first, each with the part of the page that matched. In a test
  of 44 questions worded differently from the documents, the right
  document came first 30 times (matching words alone: 19; the exact
  phrase: never).
- A name, a number or a code (an order or invoice number) finds the pages
  that have it and nothing else. "These exact words" searches for a
  phrase as before. A second copy of the same file is named beside the
  first instead of doubling every result.
- Questions are understood in English. Chinese (and Japanese and Korean)
  is matched by its characters, so searching in Chinese finds the pages
  with those words, in the best order.
- It runs on your computer: a 4 MB table of word meanings comes with
  ZPDF, nothing is sent anywhere, and a folder is prepared once and then
  searched in moments. On the command line: `pdfm search FOLDER "…" --best`.

## 0.20.0

- The panel beside an open document suggests more: "Make it fillable" for
  a form you can't type in yet, and "Sign it" for a file with an empty
  signature field.
- Tools that start from several files (Merge, Compare, Interleave, and
  the tools that turn pictures, Office files and web pages into PDFs)
  open on a large drop area that says what to add; their options appear
  once the files are there.
- One list of recent files, the same on the start screen and in the
  reader: each file with what it is, and two files of the same name told
  apart by their folder.
- Movement where it shows what happened: panels and the search box open
  softly, a running tool's bar shimmers, results and messages arrive and
  leave gently. None of it with Windows' "reduce motion" on.
- Frosted surfaces read properly in the dark theme; saving a result and
  removing a recent file say so in a short message.
- Opening a PDF while ZPDF is running brings its window to the front more
  reliably. After "Add a password", the note names the protected copy.

## 0.19.0

- A new look and a new way in. ZPDF opens on a start screen: drop or open
  a PDF, or pick up a recent file. Each recent file says what it is at a
  glance: its pages and size, and whether it is scanned, searchable,
  protected, signed or a form.
- With a document open, a panel beside it shows what the file is and what
  fits it: a scan with no text is offered "Make it searchable", a large
  file "Make it smaller", a signed one "Check its signatures". Common
  tools are one click away, with their options in the panel.
- A tool run from the panel works on the open file and opens its result
  as a new tab beside the original; nothing is uploaded again, and the
  original stays as it was. T shows and hides the panel.
- The long list of tools at the side is now a slim rail with five groups:
  Read, Pages, Convert, Protect and All. Every tool is still there, and
  the search box at the top (Ctrl+K, or /) finds any of them.
- Layered surfaces, softer corners and new type, in light and dark. The
  theme choice has moved into Settings.
- PDF → Word's built-in converter reads pages the way the other exports
  do. Columns of text come out one after the other where they were read
  straight across, headings are headings, tables are real Word tables,
  lists keep their items, and bold, italic and links are kept. Documents
  made of text, tables and scans convert well; heavily designed pages
  (brochures with panels, illustrations made of many small drawings) are
  better than before but not yet right everywhere.
- Scanned pages that have been made searchable convert properly: the
  built-in converter added stray letters to their words ("committee e
  met on Tuesday y") and flattened their tables.
- In the HTML export too, an ordinary line of a scanned page is no longer
  taken for a heading because its recognised size differs a little.
- Designed pages read better in the Word and HTML exports: a grid of
  features (a heading over a paragraph, side by side) is read one feature
  at a time, two columns of sentences aren't turned into a table, the
  labels inside a screenshot stay in the picture, page numbers are left
  out, and a bold sentence or a number is no longer a heading.

## 0.17.0

- PDF/A without Ghostscript. ZPDF now converts to PDF/A-1b, -2b and -3b
  itself: it adds what the standard asks for (the PDF/A mark, an sRGB
  colour profile, printing links), takes out what it forbids (scripts,
  protection, attachments in parts 1 and 2) and leaves the pages as they
  are. Scans and files made by browsers and Office need nothing else.
- Fonts that aren't in the file (Helvetica, Times, Courier in older PDFs)
  are embedded from the computer's own: Arial, Times New Roman and
  Courier New have the same letter widths, so no line moves. A font
  without such a stand-in stops the conversion with a message naming it.
- Ghostscript, when installed, is still used for a file ZPDF can't put
  right alone, and `pdfm pdfa --engine ghostscript` asks for it by name.
- Every converted file is checked with ZPDF's own PDF/A checks before it
  is handed over.

## 0.16.0

- Compress keeps scanned text sharp. At Medium and High, a scanned page is
  stored as a black-and-white text shape at the scan's full resolution
  over a low-resolution background, with the ink's colour kept, instead
  of being blurred down as a whole. The file is about as small as before
  and the text stays as sharp as the scan. On by default; "Keep scanned
  text sharp" in Compress, or `--no-sharp-scans`, turns it off.
- When something goes wrong, the message carries a short error ID, and
  ZPDF keeps a log of what happened (the tools run, how long they took, and
  errors), with document names and your user folder left out. Settings ›
  About › Copy diagnostics copies the details needed to report a problem;
  Open log folder shows the log.
- Damaged and unusual PDFs (cut short, broken cross-references, looping
  page trees, bad pictures and fonts, no pages, empty or oddly rotated
  pages) now get a plain message from every tool instead of an unexpected
  error, and messages name your file rather than ZPDF's working folder.
  Every tool is tested on a set of such files.
- Security: converting Word, Excel and PowerPoint files never runs their
  macros; a saved web page can't pull other files from your PC into the
  PDF it's printed to; Ghostscript runs in its safe mode; the file catalog
  can't turn a document title into a spreadsheet formula; Settings only
  accepts ZPDF's own update repositories; Windows programs are started by
  their full path.
- Performance limits: checks that memory follows a file's size, not its
  page count, for merging, compressing and OCR, and that a 200 MB file
  reaches the reader in pieces. They run when a version is released.
- PDF → Word with "Best available": if Microsoft Word fails or doesn't
  finish (on some PCs it never does when another program drives it), ZPDF's
  own converter is used instead and the result says so, rather than a wait
  of five minutes and an error. A Word that doesn't answer is closed, not
  left running out of sight.
- Web page → PDF no longer fails when Edge hands the printing to a browser
  process of its own and that one finishes a moment later.

## 0.15.1

- Updating or installing on a PC whose newest Python is one the built-in OCR
  engine has no version for yet (Python 3.15 when it came out) failed. The
  installer now picks Python 3.10 to 3.14, installing Python 3.13 for ZPDF
  if there's none, and moves an existing ZPDF onto it. If the OCR engine
  still can't be installed, ZPDF is installed or updated without it and
  says so, rather than not at all.
- Publishing a release checks first that GitHub's gh is installed and
  signed in and that git has a name and email for the version tag, and says
  plainly if the release went out but its tag didn't.

## 0.15.0

- Releases for friends: each version is published on ZPDF-releases as one
  zip with the installer, its SHA-256 beside it. No GitHub account is needed
  to download or to update.
- The Update button follows those releases and checks the download's
  checksum before installing it. No token to set up any more (a development
  copy can still follow the private repository with one).
- Licence: ZPDF is shared under the PolyForm Internal Use License 1.0.0,
  with personal use added: use it at home or at work and change it for your
  own use, but don't pass it on. It comes as is, without warranty.
- Settings has an About section with the licence and the notices of the
  software by others that ZPDF includes or installs.
- `packaging/release.py` checks a version (the tests, the app build and its
  self-test), makes the release files and publishes them.

## 0.14.0

- OCR is built in: PaddleOCR's PP-OCR models, run with ONNX Runtime, read
  scans with nothing else to install. On a hard set of test scans the mean
  character error rate is 0.3 %, against 35.6 % for Tesseract with its
  English data.
- Sideways and upside-down pages are turned upright, two-column pages are
  read column by column, and table rows stay together.
- Russian, other Cyrillic, Korean, Arabic, Persian, Hindi, Thai, Greek,
  Tamil and Telugu: the reading model for the script is fetched once and
  checked against its published checksum.
- The text layer works in every reader and keeps files fit for PDF/A.
- Clean up scans can turn pages upright without Tesseract.
- Tesseract stays as a second engine; the installer offers it and
  Ghostscript as extras.

## 0.13.0

- True redaction: what's under the boxes is removed, the rest of the page
  stays text. Also on scanned pages with OCR text.
- Accessibility: tag PDFs for screen readers and check them, like Acrobat's
  accessibility check.
- PDF to PowerPoint and PDF to HTML, with tables, lists and columns.
- Password permissions, attached files, page labels, repair and fast web view.
- Stamps in the reader, a comment summary, FDF and XFDF export and import,
  and web page to PDF.
- Form formats, totals and checks, with form scripts running in the reader.
- Text editing flows within its paragraph, with a font picker.

## 0.12.0

- Make a printed form fillable: ZPDF finds its fields by itself.
- Radio buttons, dropdowns and list boxes.
- PDF/A check.

## 0.11.0

- Edit pictures and links in the reader.
- Sign with a digital ID and check signatures.
- PDF to Excel.

## 0.10.0

- Measuring: rectangles, cut-outs, counts and angles, with names, groups
  and colours, kept with the file, as CSV, or saved into the PDF.
- Compare drawing revisions in the reader.

## 0.9.0

- Save in place (Ctrl+S) and Save as in the file's folder; big files open
  in pieces.
- Notes, comments, underline, strikeout and shapes in the reader.
- Page tools: blank pages, split at bookmarks or by size, booklets, trim
  white margins.
- Drawing scales stored in the PDF are read.

## 0.8.0 and earlier

- 0.8: measuring with path lengths, a list with totals and units, undo and
  redo; safer reading of broken files.
- 0.7: live previews, favourite tools and clearer tool pages.
- 0.6: drawing scales, true paper size, a measure tool that snaps to the
  drawing's lines, and text edits that stay in place.
- 0.5 and before: the tools, the reader, the desktop app and the Windows
  installer.
