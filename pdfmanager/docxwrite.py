# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Writes the pages wordpage.py worked out as a Word document (.docx).

Lengths are twips (1/20 point) in paragraphs and tables, points in what is
placed on the page. Every line has an exact height: Word and LibreOffice then
set its baseline at 80% of it, so that text lands where the PDF has it."""

import os
import re
import tempfile
import urllib.parse
import zipfile
from pathlib import Path
from typing import NamedTuple
from xml.sax.saxutils import escape

EMU = 12700        # per point
WIDEST = 1584      # points: the largest page Word takes (22 inches)
_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


class Look(NamedTuple):
    """How a run looks. ``size`` in half points, ``spacing`` twips added to
    each letter, ``scale`` its width in percent, ``href`` a web address or
    "#page-N"; ``vanish``: Word's hidden text;
    ``shift``: half points above (or below) the line; ``rtl``: read from the
    right."""
    family: str = "Arial"
    size: int = 20
    bold: bool = False
    italic: bool = False
    color: str = "000000"
    under: bool = False
    raised: int = 0
    spacing: int = 0
    scale: int = 100
    href: str = None
    vanish: bool = False
    shift: int = 0
    rtl: bool = False


class Run(NamedTuple):
    """Text in one look. "\\t" is a tab, "\\n" a new line in the paragraph,
    "\\xad" a hyphen that shows only at the end of a line."""
    text: str
    look: Look


class Para:
    """A paragraph; x positions count from the left of what it is in, or
    from the right when it is read from there (``rtl``: left is then right)."""

    def __init__(self, runs=(), line=240, before=0, left=0, right=0, first=0, align="left", tabs=(), level=0,
                 item=False, frame=None, rtl=False):
        self.runs, self.line, self.before = list(runs), line, before
        self.left, self.right, self.first, self.align = left, right, first, align
        self.tabs = list(tabs)      # [(position, "left" | "right" | "center", leader or None)]
        self.level, self.item, self.rtl = level, item, rtl
        self.frame = frame          # (x, y, width, height) on the page: out of the text's flow


class Cell:
    def __init__(self, content=(), span=1, merge=None, borders=None, fill=None):
        self.content, self.span = list(content), span
        self.merge = merge          # "restart" | "continue": one cell with the one below or above
        self.borders = borders or {}  # {"top" | "left" | "bottom" | "right": (points, "RRGGBB")}
        self.fill = fill


class Table:
    """``left``: from the left of what it is in; ``rows``: [(height, [Cell])];
    ``whole``: a row is not to go on on the next page."""

    def __init__(self, left, widths, rows, whole=True):
        self.left, self.widths, self.rows, self.whole = left, widths, rows, whole


class Shape(NamedTuple):
    """A line (no height or no width) or a box, in points on the page."""
    x0: float
    y0: float
    x1: float
    y1: float
    fill: str = None
    stroke: str = None
    width: float = 0.0
    dashed: bool = False


class Picture(NamedTuple):
    x0: float
    y0: float
    x1: float
    y1: float
    data: bytes
    kind: str  # "png" | "jpeg"


class Label(NamedTuple):
    """Text at a place of its own, turned by ``angle`` (clockwise)."""
    x0: float  # the box before it is turned about its middle
    y0: float
    x1: float
    y1: float
    angle: int
    para: Para
    behind: bool = False


class Sheet:
    """A page: its size in points, ``body`` (Paras and Tables, one under the
    other from the margins), ``frames`` (Paras with a place of their own),
    ``placed`` (Shapes, Pictures and Labels, the lowest first) and ``margins``
    ((left, top, right, bottom) in twips)."""

    def __init__(self, width, height, body=(), frames=(), placed=(), margins=(0, 0, 0, 0)):
        self.width, self.height = width, height
        self.body, self.frames, self.placed = list(body), list(frames), list(placed)
        self.margins = margins


def fit(sheet):
    """Make a page that is larger than Word takes as large as it takes."""
    by = WIDEST / max(sheet.width, sheet.height, WIDEST)
    if by == 1:
        return sheet
    twips = lambda n: round(n * by)  # noqa: E731

    def content(items):
        for item in items:
            if isinstance(item, Table):
                item.left, item.widths = twips(item.left), [twips(w) for w in item.widths]
                item.rows = [(twips(height), cells) for height, cells in item.rows]
                for cell in (c for _, cells in item.rows for c in cells):
                    cell.borders = {side: (width * by, color) for side, (width, color) in cell.borders.items()}
                    content(cell.content)
                continue
            item.line, item.before = max(20, twips(item.line)), twips(item.before)
            item.left, item.right, item.first = twips(item.left), twips(item.right), twips(item.first)
            item.tabs = [(twips(at), kind, leader) for at, kind, leader in item.tabs]
            item.frame = item.frame and tuple(twips(n) for n in item.frame)
            item.runs = [Run(text, look._replace(size=max(2, twips(look.size)), spacing=twips(look.spacing),
                                                 shift=twips(look.shift))) for text, look in item.runs]

    content(sheet.body + sheet.frames + [item.para for item in sheet.placed if isinstance(item, Label)])
    sheet.placed = [item._replace(x0=item.x0 * by, y0=item.y0 * by, x1=item.x1 * by, y1=item.y1 * by,
                                  **({"width": item.width * by} if isinstance(item, Shape) else {}))
                    for item in sheet.placed]
    sheet.width, sheet.height = sheet.width * by, sheet.height * by
    sheet.margins = tuple(twips(n) for n in sheet.margins)
    return sheet


_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
       'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
       'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture" '
       'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
       'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
       'xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing" '
       'mc:Ignorable="wp14"')
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006"
_WML = "application/vnd.openxmlformats-officedocument.wordprocessingml"

_TYPES = (_HEAD + f'<Types xmlns="{_PACKAGE}/content-types">'
          f'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Default Extension="jpeg" ContentType="image/jpeg"/><Default Extension="png" ContentType="image/png"/>'
          f'<Override PartName="/word/document.xml" ContentType="{_WML}.document.main+xml"/>'
          f'<Override PartName="/word/styles.xml" ContentType="{_WML}.styles+xml"/>'
          f'<Override PartName="/word/settings.xml" ContentType="{_WML}.settings+xml"/>'
          '<Override PartName="/docProps/core.xml" '
          'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>')
_RELS = (_HEAD + f'<Relationships xmlns="{_PACKAGE}/relationships">'
         f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="word/document.xml"/>'
         f'<Relationship Id="rId2" Type="{_PACKAGE}/relationships/metadata/core-properties" '
         'Target="docProps/core.xml"/></Relationships>')
_SETTINGS = (_HEAD + '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
             '<w:defaultTabStop w:val="720"/><w:characterSpacingControl w:val="doNotCompress"/><w:compat>'
             '<w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" '
             'w:val="15"/></w:compat></w:settings>')


def _attr(text):
    return escape(_BAD.sub("", str(text)), {'"': "&quot;"})


def _fonts(family):
    name = _attr(family)
    return f'<w:rFonts w:ascii="{name}" w:hAnsi="{name}" w:eastAsia="{name}" w:cs="{name}"/>'


def _styles(plain, lang):
    """The styles: the text's own look, and headings and list items that
    change nothing but what they are (their look is on the text itself)."""
    kinds = "".join(
        f'<w:style w:type="paragraph" w:styleId="Heading{n}"><w:name w:val="heading {n}"/><w:basedOn '
        'w:val="Normal"/><w:next w:val="Normal"/><w:uiPriority w:val="9"/><w:qFormat/>'
        f'<w:pPr><w:outlineLvl w:val="{n - 1}"/></w:pPr></w:style>' for n in (1, 2, 3))
    language = f'<w:lang w:val="{_attr(lang)}"/>' if lang else ""
    return (_HEAD + '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f'<w:docDefaults><w:rPrDefault><w:rPr>{_fonts(plain.family)}<w:sz w:val="{plain.size}"/>'
            f'<w:szCs w:val="{plain.size}"/>{language}</w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>'
            '<w:widowControl w:val="0"/><w:autoSpaceDE w:val="0"/><w:autoSpaceDN w:val="0"/>'
            '<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/></w:pPr></w:pPrDefault>'
            '</w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name '
            'w:val="Normal"/><w:qFormat/></w:style>'
            '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/>'
            '<w:uiPriority w:val="99"/><w:semiHidden/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar>'
            '<w:top w:w="0" w:type="dxa"/><w:left w:w="0" w:type="dxa"/><w:bottom w:w="0" w:type="dxa"/>'
            '<w:right w:w="0" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
            + kinds +
            '<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn '
            'w:val="Normal"/><w:uiPriority w:val="34"/><w:qFormat/></w:style></w:styles>')


class _Writer:
    def __init__(self, plain):
        self.plain = plain
        self.rels, self.media, self.links, self.count = [], [], {}, 0
        self.targets = set()  # pages that links in the file go to

    # -- text ----------------------------------------------------------------------

    def _look(self, look):
        out, plain = [], self.plain
        if look.family != plain.family:
            out.append(_fonts(look.family))
        for tag, on in (("b", look.bold), ("bCs", look.bold and look.rtl), ("i", look.italic),
                        ("iCs", look.italic and look.rtl), ("vanish", look.vanish)):
            if on:
                out.append(f"<w:{tag}/>")
        if look.color != "000000":
            out.append(f'<w:color w:val="{look.color}"/>')
        if look.spacing:
            out.append(f'<w:spacing w:val="{look.spacing}"/>')
        if look.scale != 100:
            out.append(f'<w:w w:val="{look.scale}"/>')
        if look.shift:
            out.append(f'<w:position w:val="{look.shift}"/>')
        if look.size != plain.size:
            out.append(f'<w:sz w:val="{look.size}"/><w:szCs w:val="{look.size}"/>')
        if look.under:
            out.append('<w:u w:val="single"/>')
        if look.raised:
            out.append(f'<w:vertAlign w:val="{"superscript" if look.raised > 0 else "subscript"}"/>')
        if look.rtl:
            out.append("<w:rtl/>")
        return f'<w:rPr>{"".join(out)}</w:rPr>' if out else ""

    def _link(self, href):
        """The opening tag of a link, or "" when it goes nowhere."""
        if not href:
            return ""
        if href.startswith("#page-"):
            self.targets.add(int(href[6:]))
            return f'<w:hyperlink w:anchor="page_{int(href[6:])}">'
        if href not in self.links:
            self.links[href] = f"rIdLink{len(self.links) + 1}"
            target = urllib.parse.quote(_BAD.sub("", href), safe=":/?#[]@!$&'()*+,;=%~")
            self.rels.append(f'<Relationship Id="{self.links[href]}" Type="{_REL}/hyperlink" '
                             f'Target="{_attr(target)}" TargetMode="External"/>')
        return f'<w:hyperlink r:id="{self.links[href]}">'

    def _runs(self, runs):
        out, current = [], None
        for text, look in runs:
            if look.href != current:
                if current:
                    out.append("</w:hyperlink>")
                current = look.href
                if current:
                    out.append(self._link(current))
            parts = []
            for piece in re.split("([\t\n\xad])", _BAD.sub("", text)):
                if piece in ("\t", "\n", "\xad"):
                    parts.append({"\t": "<w:tab/>", "\n": "<w:br/>", "\xad": "<w:softHyphen/>"}[piece])
                elif piece:
                    keep = ' xml:space="preserve"' if piece != piece.strip() else ""
                    parts.append(f"<w:t{keep}>{escape(piece)}</w:t>")
            if parts:
                out.append(f'<w:r>{self._look(look)}{"".join(parts)}</w:r>')
        if current:
            out.append("</w:hyperlink>")
        return "".join(out)

    def para(self, para, first="", inside=""):
        """``first``: more paragraph properties; ``inside``: XML before its text."""
        out = []
        style = f"Heading{para.level}" if para.level else "ListParagraph" if para.item else ""
        if style:
            out.append(f'<w:pStyle w:val="{style}"/>')
        out.append(first)
        if para.frame:
            x, y, w, h = (round(v) for v in para.frame)
            out.append(f'<w:framePr w:w="{w}" w:h="{h}" w:hRule="exact" w:hSpace="0" w:wrap="around" '
                       f'w:vAnchor="page" w:hAnchor="page" w:x="{x}" w:y="{y}"/>')
        if para.tabs:
            out.append("<w:tabs>" + "".join(
                f'<w:tab w:val="{kind}"{f" w:leader={chr(34)}{leader}{chr(34)}" if leader else ""} '
                f'w:pos="{round(at)}"/>' for at, kind, leader in sorted(para.tabs, key=lambda t: t[0])) + "</w:tabs>")
        if para.rtl:
            out.append("<w:bidi/>")
        out.append(f'<w:spacing w:before="{round(para.before)}" w:after="0" w:line="{max(1, round(para.line))}" '
                   'w:lineRule="exact"/>')
        left, right, start = round(para.left), round(para.right), round(para.first)
        if left or right or start:
            kind = f' w:firstLine="{start}"' if start > 0 else f' w:hanging="{-start}"' if start else ""
            out.append(f'<w:ind w:left="{left}" w:right="{right}"{kind}/>')
        if para.align != "left":
            out.append(f'<w:jc w:val="{para.align}"/>')
        if not para.runs:  # the mark of an empty paragraph is no taller than its line
            size = max(2, min(self.plain.size, int(para.line / 10 * 0.8)))
            out.append(f'<w:rPr><w:sz w:val="{size}"/><w:szCs w:val="{size}"/></w:rPr>')
        return f'<w:p><w:pPr>{"".join(out)}</w:pPr>{inside}{self._runs(para.runs)}</w:p>'

    # -- tables --------------------------------------------------------------------

    def table(self, table):
        widths = [max(1, round(w)) for w in table.widths]
        out = [f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/><w:tblInd w:w="{round(table.left)}" '
               'w:type="dxa"/><w:tblLayout w:type="fixed"/><w:tblCellMar><w:left w:w="0" w:type="dxa"/>'
               '<w:right w:w="0" w:type="dxa"/></w:tblCellMar></w:tblPr><w:tblGrid>'
               + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>"]
        for height, cells in table.rows:
            whole = "<w:cantSplit/>" if table.whole else ""
            out.append(f'<w:tr><w:trPr>{whole}<w:trHeight w:val="{max(1, round(height))}" '
                       'w:hRule="atLeast"/></w:trPr>')
            at = 0
            for cell in cells:
                width, at = sum(widths[at:at + cell.span]), at + cell.span
                out.append(f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>')
                if cell.span > 1:
                    out.append(f'<w:gridSpan w:val="{cell.span}"/>')
                if cell.merge:
                    out.append('<w:vMerge w:val="restart"/>' if cell.merge == "restart" else "<w:vMerge/>")
                if cell.borders:
                    out.append("<w:tcBorders>" + "".join(
                        f'<w:{side} w:val="single" w:sz="{max(2, min(96, round(cell.borders[side][0] * 8)))}" '
                        f'w:space="0" w:color="{cell.borders[side][1]}"/>'
                        for side in ("top", "left", "bottom", "right") if side in cell.borders) + "</w:tcBorders>")
                if cell.fill:
                    out.append(f'<w:shd w:val="clear" w:color="auto" w:fill="{cell.fill}"/>')
                out.append("</w:tcPr>" + self.content(cell.content, closed=True) + "</w:tc>")
            out.append("</w:tr>")
        return "".join(out) + "</w:tbl>"

    def content(self, things, closed=False):
        """``closed``: it must end with a paragraph (in a cell)."""
        out = [self.table(t) if isinstance(t, Table) else self.para(t) for t in things]
        if closed and (not things or isinstance(things[-1], Table)):
            out.append(self.para(Para(line=20)))
        return "".join(out)

    # -- placed things ---------------------------------------------------------------

    def _anchor(self, box, graphic, behind, angle=0):
        x0, y0, x1, y1 = box
        self.count += 1
        cx, cy = max(0, round((x1 - x0) * EMU)), max(0, round((y1 - y0) * EMU))
        return (f'<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{self.count}" '
                f'behindDoc="{int(behind)}" locked="0" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
                f'<wp:positionH relativeFrom="page"><wp:posOffset>{round(x0 * EMU)}</wp:posOffset></wp:positionH>'
                f'<wp:positionV relativeFrom="page"><wp:posOffset>{round(y0 * EMU)}</wp:posOffset></wp:positionV>'
                f'<wp:extent cx="{cx}" cy="{cy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>'
                f'<wp:docPr id="{self.count}" name="Item {self.count}"/><wp:cNvGraphicFramePr/>'
                f'<a:graphic>{graphic}</a:graphic></wp:anchor>')

    def _picture(self, p):
        name = f"image{len(self.media) + 1}.{p.kind}"
        self.media.append((name, p.data))
        rid = f"rIdImg{len(self.media)}"
        self.rels.append(f'<Relationship Id="{rid}" Type="{_REL}/image" Target="media/{name}"/>')
        cx, cy = round((p.x1 - p.x0) * EMU), round((p.y1 - p.y0) * EMU)
        graphic = ('<a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:pic>'
                   f'<pic:nvPicPr><pic:cNvPr id="{len(self.media)}" name="{name}"/><pic:cNvPicPr/></pic:nvPicPr>'
                   f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                   f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
                   '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic></a:graphicData>')
        return f"<w:r><w:drawing>{self._anchor(p[:4], graphic, True)}</w:drawing></w:r>"

    def _wps(self, box, look, behind, kind="rect", angle=0, text="", body="", warp=""):
        cx, cy = round((box[2] - box[0]) * EMU), round((box[3] - box[1]) * EMU)
        turn = f' rot="{angle * 60000}"' if angle else ""
        what = '<wps:cNvSpPr txBox="1"/>' if text else "<wps:cNvSpPr/>"
        graphic = ('<a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"><wps:wsp>'
                   f'{what}<wps:spPr><a:xfrm{turn}><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
                   f'<a:prstGeom prst="{kind}"><a:avLst/></a:prstGeom>{look}</wps:spPr>{text}'
                   f'<wps:bodyPr lIns="0" tIns="0" rIns="0" bIns="0" anchor="t"{body}>{warp}</wps:bodyPr></wps:wsp></a:graphicData>')
        return ('<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>'
                f"{self._anchor(box, graphic, behind)}</w:drawing></mc:Choice></mc:AlternateContent></w:r>")

    def _shape(self, s):
        fill = f'<a:solidFill><a:srgbClr val="{s.fill}"/></a:solidFill>' if s.fill else "<a:noFill/>"
        line = "<a:ln><a:noFill/></a:ln>"
        if s.stroke:
            dash = '<a:prstDash val="dash"/>' if s.dashed else ""
            line = (f'<a:ln w="{max(1, round(s.width * EMU))}"><a:solidFill><a:srgbClr val="{s.stroke}"/>'
                    f"</a:solidFill>{dash}</a:ln>")
        flat = s.x0 == s.x1 or s.y0 == s.y1
        return self._wps(s[:4], (("" if flat else fill) + line), True, "line" if flat else "rect")

    def _label(self, label):
        turned = {90: ' vert="vert"', 270: ' vert="vert270"'}.get(label.angle, "")
        text = f"<wps:txbx><w:txbxContent>{self.para(label.para)}</w:txbxContent></wps:txbx>"
        box, angle = label[:4], label.angle
        if turned:  # the box as it stands on the page
            (x0, y0, x1, y1), angle = box, 0
            mx, my, w, h = (x0 + x1) / 2, (y0 + y1) / 2, y1 - y0, x1 - x0
            box = (mx - w / 2, my - h / 2, mx + w / 2, my + h / 2)
        # At any other angle the text is WordArt, which fills its box.
        warp = '<a:prstTxWarp prst="textPlain"><a:avLst/></a:prstTxWarp>' if angle % 90 else ""
        return self._wps(box, "<a:noFill/><a:ln><a:noFill/></a:ln>", label.behind, angle=angle, text=text,
                         body=f'{turned} wrap="none"', warp=warp)

    def placed(self, things):
        return "".join(self._picture(t) if isinstance(t, Picture) else self._label(t) if isinstance(t, Label)
                       else self._shape(t) for t in things)


def _section(sheet, last):
    left, top, right, bottom = sheet.margins
    w, h = round(sheet.width * 20), round(sheet.height * 20)
    turned = ' w:orient="landscape"' if w > h else ""
    kind = "" if last else '<w:type w:val="nextPage"/>'
    return (f'<w:sectPr>{kind}<w:pgSz w:w="{w}" w:h="{h}"{turned}/><w:pgMar w:top="{top}" w:right="{right}" '
            f'w:bottom="{bottom}" w:left="{left}" w:header="0" w:footer="0" w:gutter="0"/></w:sectPr>')


def write(sheets, output, plain=None, title="", lang=""):
    """Write ``sheets`` (an iterable of Sheet) to ``output``. ``plain``: the
    look of most of the text. Returns the path."""
    writer = _Writer(plain or Look())
    pages = []  # [((size, margins), xml of the page but for its bookmark and break)]
    for sheet in sheets:
        body = list(sheet.body)
        if not body or isinstance(body[0], Table):  # what the page's shapes hang on
            body.insert(0, Para(line=20))
        head = "".join(writer.para(f) for f in sheet.frames)
        placed = writer.placed(sheet.placed)
        kind = (round(sheet.width * 20), round(sheet.height * 20), sheet.margins)
        pages.append((kind, sheet, head, body, placed))
    out = []
    for n, (kind, sheet, head, body, placed) in enumerate(pages):
        fresh = n > 0 and pages[n - 1][0] == kind  # else a section break has started the page
        ends = n + 1 < len(pages) and pages[n + 1][0] != kind
        out.append(head)
        mark = (f'<w:bookmarkStart w:id="{n + 1}" w:name="page_{n + 1}"/><w:bookmarkEnd w:id="{n + 1}"/>'
                if n + 1 in writer.targets else "")
        out.append(writer.para(body[0], "<w:pageBreakBefore/>" if fresh else "", mark + placed))
        if ends:
            tail = _section(sheet, False)
            out.append(writer.content(body[1:]))
            out.append(f'<w:p><w:pPr><w:spacing w:before="0" w:after="0" w:line="20" w:lineRule="exact"/>{tail}'
                       "</w:pPr></w:p>")
        else:
            out.append(writer.content(body[1:], closed=n + 1 == len(pages) or isinstance(body[-1], Table)))
    last = pages[-1][1] if pages else Sheet(595, 842)
    document = (_HEAD + f'<w:document {_NS}><w:body>{"".join(out)}'
                f"{_section(last, True)}</w:body></w:document>")
    rels = (_HEAD + f'<Relationships xmlns="{_PACKAGE}/relationships"><Relationship Id="rIdStyles" '
            f'Type="{_REL}/styles" Target="styles.xml"/><Relationship Id="rIdSettings" Type="{_REL}/settings" '
            f'Target="settings.xml"/>{"".join(writer.rels)}</Relationships>')
    props = (_HEAD + f'<cp:coreProperties xmlns:cp="{_PACKAGE}/metadata/core-properties" '
             'xmlns:dc="http://purl.org/dc/elements/1.1/">'
             f"<dc:title>{escape(_BAD.sub('', title))}</dc:title><dc:creator>ZPDF</dc:creator></cp:coreProperties>")
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, part = tempfile.mkstemp(prefix=f".{output.name}.", suffix=".part", dir=output.parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in (("[Content_Types].xml", _TYPES), ("_rels/.rels", _RELS), ("docProps/core.xml", props),
                               ("word/document.xml", document), ("word/styles.xml", _styles(writer.plain, lang)),
                               ("word/settings.xml", _SETTINGS), ("word/_rels/document.xml.rels", rels)):
                z.writestr(name, data)
            for name, data in writer.media:  # already packed
                z.writestr(f"word/media/{name}", data, zipfile.ZIP_STORED)
        os.replace(part, output)
    except BaseException:
        Path(part).unlink(missing_ok=True)
        raise
    return output
