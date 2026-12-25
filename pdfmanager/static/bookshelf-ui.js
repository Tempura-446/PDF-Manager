/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Continue Reading strip + Visual Cover-Art Bookshelf UI builder (E-Books 3.0).

/* global api, jsonApi, el, plural, showError, appToast */

const MAX_THUMB_CACHE = 120;
const MAX_CONCURRENT_THUMBS = 4;
const _EBOOK_EXTS = new Set(["EPUB", "FB2", "FB2.ZIP", "MOBI", "PRC", "AZW", "AZW3"]);
const _shelfThumbCache = new Map();  // id -> objectUrl

function _thumbCacheGet(id) {
  const url = _shelfThumbCache.get(id);
  if (!url) return null;
  _shelfThumbCache.delete(id);
  _shelfThumbCache.set(id, url);
  return url;
}

function _thumbCachePut(id, url) {
  if (_shelfThumbCache.has(id)) {
    const prev = _shelfThumbCache.get(id);
    _shelfThumbCache.delete(id);
    if (prev && prev !== url) {
      try { URL.revokeObjectURL(prev); } catch {}
    }
  }
  _shelfThumbCache.set(id, url);
  while (_shelfThumbCache.size > MAX_THUMB_CACHE) {
    const oldKey = _shelfThumbCache.keys().next().value;
    const oldUrl = _shelfThumbCache.get(oldKey);
    _shelfThumbCache.delete(oldKey);
    if (oldUrl) {
      try { URL.revokeObjectURL(oldUrl); } catch {}
    }
  }
}

// Connect Phone: nothing on the network reaches ZPDF until the switch here is
// turned on; it goes off again with ZPDF.
async function connectPhone() {
  let qrUrl = "";
  const allow = el("input", { type: "checkbox" });
  const note = el("p", { class: "dlg-hint" });
  const image = el("img", { alt: "QR code: the address to open on the phone", width: 220, height: 220 });
  const address = el("input", { type: "text", readOnly: true, "aria-label": "Address to open on the phone" });
  const copy = el("button", { type: "button", class: "btn secondary pb-small", onclick: async () => {
    try {
      await navigator.clipboard.writeText(address.value);
      appToast("Address copied.");
    } catch {
      address.select();  // to copy by hand
    }
  } }, "Copy");
  const pair = el("div", { class: "phone-pair", hidden: true },
    el("div", { class: "phone-qr" }, image),
    el("div", { class: "phone-address" }, address, copy));
  const status = el("p", { class: "dlg-status err", role: "alert" });
  const dialog = el("dialog", { class: "app-dialog phone-dialog", "aria-labelledby": "phone-title" },
    el("form", { method: "dialog" },
      el("h2", { id: "phone-title" }, "Connect Phone"),
      el("p", {}, "Scan pages with your phone's camera, or send files to this computer. They go over your own Wi-Fi, not the internet."),
      el("label", { class: "dlg-check" }, allow, "Allow phones on this Wi-Fi"),
      note, status, pair,
      el("div", { class: "dlg-buttons" }, el("span", { style: "flex:1" }), el("button", { class: "btn secondary" }, "Close"))));
  const show = async (info) => {
    allow.checked = info.lan_enabled;
    pair.hidden = !(info.lan_enabled && info.on_network);
    note.textContent = !info.lan_enabled ? "Off: only this computer can reach ZPDF."
      : !info.on_network ? "This computer isn't on a network. Connect it to the same Wi-Fi as the phone, then open this window again."
      : "Point the phone's camera at the code. If this computer asks whether ZPDF may be reached on private networks, allow it. This stays on until you turn it off or quit ZPDF.";
    if (pair.hidden) return;
    address.value = info.mobile_drop_url;
    const blob = await (await api("/api/companion/qr")).blob();
    URL.revokeObjectURL(qrUrl);
    image.src = qrUrl = URL.createObjectURL(blob);
  };
  allow.addEventListener("change", async () => {
    const on = allow.checked;
    allow.disabled = true;
    status.textContent = "";
    try {
      await show(await jsonApi("/api/companion/allow", { on }));
    } catch (err) {
      allow.checked = !on;
      status.textContent = err.message;
    } finally {
      allow.disabled = false;
      allow.focus();
    }
  });
  dialog.addEventListener("close", () => { URL.revokeObjectURL(qrUrl); dialog.remove(); });
  await show(await (await api("/api/companion/info")).json());
  document.body.append(dialog);
  dialog.showModal();
}

function _formatBytesShort(n) {
  const v = Number(n) || 0;
  if (v >= 1024 * 1024) return `${(v / (1024 * 1024)).toFixed(1)} MB`;
  if (v >= 1024) return `${Math.round(v / 1024)} KB`;
  return `${v} B`;
}

function _triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = el("a", { href: url, download: filename, hidden: true });
  document.body.append(a);
  a.click();
  setTimeout(() => {
    a.remove();
    try { URL.revokeObjectURL(url); } catch {}
  }, 1500);
}

function buildBookshelfSection({ inHome, openInReaderById } = {}) {
  const continueGrid = el("div", { class: "continue-grid" });
  const shelfGrid = el("div", { class: "shelf-grid" });
  const shelfFilter = el("input", { type: "search", class: "shelf-filter", placeholder: "Filter library…", "aria-label": "Filter bookshelf" });
  const addFolderBtn = el("button", { type: "button", class: "btn secondary pb-small" }, "+ Add folder");
  const shelfFoldersBar = el("div", { class: "shelf-folders" });
  const shelfMoreBar = el("div", { class: "shelf-more-bar", hidden: true });

  let shelfSeq = 0;
  let _thumbObserver = null;
  let _thumbQueue = [];
  let _thumbActive = 0;
  let activeFmt = "";
  let activeStatus = "";
  let activeSort = "natural";
  let activeTag = "";
  let favOnly = false;
  let listView = false;
  let visibleLimit = 60;
  let lastItems = [];
  let lastFolders = [];
  let lastTotalItems = 0;

  const _pumpThumbQueue = () => {
    while (_thumbActive < MAX_CONCURRENT_THUMBS && _thumbQueue.length) {
      const task = _thumbQueue.shift();
      if (!task || task.seq !== shelfSeq) continue;
      const hit = _thumbCacheGet(task.id);
      if (hit) {
        task.img.src = hit;
        continue;
      }
      _thumbActive += 1;
      api(`/api/library/thumb/${encodeURIComponent(task.id)}`)
        .then((r) => (r.ok ? r.blob() : null))
        .then((blob) => {
          if (!blob) return;
          const objUrl = URL.createObjectURL(blob);
          _thumbCachePut(task.id, objUrl);
          if (task.seq === shelfSeq) task.img.src = objUrl;
        })
        .catch(() => {})
        .finally(() => {
          _thumbActive = Math.max(0, _thumbActive - 1);
          _pumpThumbQueue();
        });
    }
  };
  const _scheduleThumb = (img, item, seq) => {
    const cached = _thumbCacheGet(item.id);
    if (cached) {
      img.src = cached;
      return;
    }
    const enqueue = () => {
      if (seq !== shelfSeq) return;
      _thumbQueue.push({ id: item.id, img, seq });
      _pumpThumbQueue();
    };
    if (typeof IntersectionObserver === "function") {
      if (!_thumbObserver) {
        _thumbObserver = new IntersectionObserver((entries) => {
          for (const entry of entries) {
            if (!entry.isIntersecting) continue;
            const target = entry.target;
            _thumbObserver?.unobserve(target);
            if (typeof target._loadThumb === "function") {
              const fn = target._loadThumb;
              target._loadThumb = null;
              fn();
            }
          }
        }, { rootMargin: "240px" });
      }
      img._loadThumb = enqueue;
      _thumbObserver.observe(img);
    } else {
      enqueue();
    }
  };
  const _resetThumbLoader = () => {
    if (_thumbObserver) {
      try { _thumbObserver.disconnect(); } catch {}
      _thumbObserver = null;
    }
    _thumbQueue = [];
  };

  let reindexing = false;
  const shelfIndexBadge = el("button", {
    type: "button",
    class: "shelf-index-badge",
    hidden: true,
    onclick: async () => {
      if (reindexing) return;
      reindexing = true;
      const prev = shelfIndexBadge.textContent;
      shelfIndexBadge.textContent = "Indexing…";
      shelfIndexBadge.disabled = true;
      try {
        const st = await jsonApi("/api/library/index/rebuild", {});
        if (!inHome()) return;
        const books = Number(st.total_books ?? st.books) || 0;
        const pages = Number(st.total_pages ?? st.pages) || 0;
        shelfIndexBadge.textContent = `${books.toLocaleString()} book${books === 1 ? "" : "s"} · ${pages.toLocaleString()} p. indexed`;
        shelfIndexBadge.hidden = books === 0;
        if (typeof appToast === "function") {
          const updated = Number(st.sync?.indexed) || 0;
          appToast(updated ? `Bookshelf index updated (${updated} book${updated === 1 ? "" : "s"} re-indexed).` : "Bookshelf index is up to date.");
        }
      } catch (err) {
        shelfIndexBadge.textContent = prev;
        if (typeof appToast === "function") appToast(err?.message || "Re-index failed");
      } finally {
        reindexing = false;
        shelfIndexBadge.disabled = false;
      }
    },
  });
  const refreshIndexStatus = async () => {
    try {
      const st = await (await api("/api/library/index/status")).json();
      if (!inHome()) return;
      const books = Number(st.total_books ?? st.books) || 0;
      const pages = Number(st.total_pages ?? st.pages) || 0;
      if (books > 0) {
        shelfIndexBadge.textContent = `${books.toLocaleString()} book${books === 1 ? "" : "s"} · ${pages.toLocaleString()} p. indexed`;
        const isFts = st.engine === "sqlite-fts5" || !!st.fts5;
        shelfIndexBadge.title = `${isFts ? "SQLite FTS5" : "SQLite"} full-text index active — click to re-index now`;
        shelfIndexBadge.hidden = false;
      } else {
        shelfIndexBadge.hidden = true;
      }
    } catch { shelfIndexBadge.hidden = true; }
  };

  const openBookInReader = async (item, extraGoto = null) => {
    const opened = await jsonApi("/api/library/open", { id: item.id });
    if (!opened?.id) return;
    const p = opened.progress || item.progress || null;
    const isEbookBook = !!opened.is_ebook || _EBOOK_EXTS.has(String(item.ext || "").toUpperCase());
    const goto = {
      ...(p && p.page > 0 ? {
        page: p.page,
        scale: p.zoom || undefined,
        rtl: typeof p.rtl === "boolean" ? p.rtl : undefined,
        spread: typeof p.spread === "boolean" ? p.spread : undefined,
      } : {}),
      ...(p?.ebook_pos ? { ebookPos: p.ebook_pos } : {}),
      ...(isEbookBook ? { openEbookView: true } : {}),
      ...(extraGoto || {}),
    };
    await openInReaderById([opened.id], Object.keys(goto).length ? goto : null);
  };

  const openBookDetails = async (item) => {
    let details = null;
    try {
      const res = await api(`/api/library/book/${encodeURIComponent(item.id)}`);
      if (res.ok) details = await res.json();
    } catch {}
    const info = details || item;
    const meta = info.metadata || {};
    const titleText = meta.title || info.title || info.stem || info.name;
    const authorText = meta.author || info.author || "";
    const seriesText = meta.series ? `${meta.series}${meta.series_index ? ` #${meta.series_index}` : ""}`
      : (info.series ? `${info.series}${info.series_index ? ` #${info.series_index}` : ""}` : "");
    const descText = meta.description || info.description || "";
    const wc = Number(meta.word_count || info.word_count || 0);
    const estMin = Number(meta.est_read_min || info.est_read_min || 0);
    const isEbook = Boolean(info.is_ebook || _EBOOK_EXTS.has(String(info.ext || "").toUpperCase()));

    const modal = el("dialog", { class: "book-detail-modal", "aria-label": `Book details: ${titleText}` });
    const covImg = el("img", { class: "book-detail-cover", alt: titleText });
    const cachedThumb = _thumbCacheGet(info.id);
    if (cachedThumb) covImg.src = cachedThumb;
    else {
      api(`/api/library/thumb/${encodeURIComponent(info.id)}`)
        .then((r) => (r.ok ? r.blob() : null))
        .then((blob) => {
          if (!blob) return;
          const obj = URL.createObjectURL(blob);
          _thumbCachePut(info.id, obj);
          covImg.src = obj;
        })
        .catch(() => {});
    }

    const close = () => {
      modal.close();
      modal.remove();
    };

    const statusSel = el("select", { class: "book-detail-select", "aria-label": "Reading status" },
      el("option", { value: "unread" }, "Unread"),
      el("option", { value: "reading" }, "Currently reading"),
      el("option", { value: "finished" }, "Finished"),
    );
    statusSel.value = info.status || "unread";
    statusSel.addEventListener("change", async () => {
      try {
        await jsonApi("/api/library/status", { id: info.id, status: statusSel.value });
        refreshShelf(shelfFilter.value);
        if (typeof appToast === "function") appToast(`Marked “${titleText}” as ${statusSel.value}.`);
      } catch (err) {
        if (typeof appToast === "function") appToast(err?.message || "Could not update status");
      }
    });

    const presetSel = el("select", { class: "book-detail-select", "aria-label": "PDF print trim size" },
      el("option", { value: "trade_6x9" }, "6×9 in (Trade Paperback)"),
      el("option", { value: "digest" }, "5.5×8.5 in (Digest Novel)"),
      el("option", { value: "a5" }, "A5 (Pocket Book)"),
      el("option", { value: "ereader" }, "6 in E-Reader Screen"),
      el("option", { value: "letter" }, "US Letter"),
      el("option", { value: "a4" }, "A4"),
    );

    const openBtn = el("button", {
      type: "button",
      class: "btn primary pb-small",
      onclick: async () => {
        close();
        try { await openBookInReader(item); } catch (err) {
          if (typeof appToast === "function") appToast(err?.message || "Could not open book");
        }
      },
    }, isEbook ? "Read in Book View" : "Open in Reader");

    const exportBtn = isEbook
      ? el("button", {
          type: "button",
          class: "btn secondary pb-small",
          onclick: async (e) => {
            const btn = e.currentTarget;
            btn.disabled = true;
            btn.textContent = "Typesetting…";
            try {
              const opened = await jsonApi("/api/library/open", { id: info.id });
              const res = await api("/api/ebook/export-pdf", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                  file_id: opened.id,
                  preset: presetSel.value,
                  font_family: "serif",
                  font_size: 11,
                  justify: true,
                  running_headers: true,
                  page_numbers: true,
                  include_cover: true,
                }),
              });
              const blob = await res.blob();
              _triggerBlobDownload(blob, `${info.stem}_${presetSel.value}.pdf`);
              if (typeof appToast === "function") appToast("Typeset PDF downloaded.");
            } catch (err) {
              if (typeof appToast === "function") appToast(err?.message || "Export failed");
            } finally {
              btn.disabled = false;
              btn.textContent = "Export Typeset PDF";
            }
          },
        }, "Export Typeset PDF")
      : (String(info.ext || "").toUpperCase() === "PDF"
          ? el("button", {
              type: "button",
              class: "btn secondary pb-small",
              onclick: async (e) => {
                const btn = e.currentTarget;
                btn.disabled = true;
                btn.textContent = "Converting…";
                try {
                  const opened = await jsonApi("/api/library/open", { id: info.id });
                  const res = await api("/api/ebook/to-epub", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ file_id: opened.id, include_cover: true, extract_images: true, split_chapters: true }),
                  });
                  const blob = await res.blob();
                  _triggerBlobDownload(blob, `${info.stem}.epub`);
                  if (typeof appToast === "function") appToast("EPUB 3.3 e-book exported.");
                } catch (err) {
                  if (typeof appToast === "function") appToast(err?.message || "EPUB export failed");
                } finally {
                  btn.disabled = false;
                  btn.textContent = "Export as EPUB";
                }
              },
            }, "Export as EPUB")
          : null);

    const factsParts = [
      info.ext || "BOOK",
      _formatBytesShort(info.size_bytes),
      ...(wc > 0 ? [`${wc.toLocaleString()} words`, `~${estMin} min read`] : []),
      ...(meta.language ? [meta.language.toUpperCase()] : []),
      ...(meta.isbn ? [`ISBN ${meta.isbn}`] : []),
    ];

    const tocList = Array.isArray(details?.toc) && details.toc.length
      ? el("div", { class: "book-detail-toc" },
          el("div", { class: "book-detail-subhead" }, `Chapters (${details.toc.length})`),
          el("ol", { class: "book-detail-toc-list" },
            ...details.toc.slice(0, 12).map((t) => el("li", { style: `padding-left:${(t.level || 0) * 10}px` }, t.title))))
      : null;

    modal.append(
      el("div", { class: "book-detail-head" },
        el("strong", {}, "Book Details"),
        el("button", { type: "button", class: "btn secondary pb-small", onclick: close }, "Close"),
      ),
      el("div", { class: "book-detail-body" },
        covImg,
        el("div", { class: "book-detail-meta" },
          el("h3", { class: "book-detail-title" }, titleText),
          authorText ? el("div", { class: "book-detail-author" }, `by ${authorText}`) : null,
          seriesText ? el("div", { class: "book-detail-series" }, `Series: ${seriesText}`) : null,
          el("div", { class: "book-detail-facts" }, factsParts.join(" · ")),
          meta.publisher ? el("div", { class: "book-detail-pub" }, `Publisher: ${meta.publisher}${meta.published ? ` (${meta.published})` : ""}`) : null,
          descText ? el("p", { class: "book-detail-desc" }, descText) : null,
          el("div", { class: "book-detail-row" },
            el("label", { class: "book-detail-label" }, "Reading status ", statusSel),
          ),
          isEbook ? el("div", { class: "book-detail-row" },
            el("label", { class: "book-detail-label" }, "PDF print preset ", presetSel),
          ) : null,
          el("div", { class: "book-detail-actions" }, openBtn, exportBtn),
          tocList,
        ),
      ),
    );
    modal.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
    modal.addEventListener("click", (e) => { if (e.target === modal) close(); });
    document.body.append(modal);
    modal.showModal();
  };

  const shelfTagsBar = el("div", { class: "shelf-tags-bar", hidden: true });
  const shelfControlsBar = el("div", { class: "shelf-controls", hidden: true });

  const makeBookCard = (item, seq, { compact = false } = {}) => {
    const img = el("img", {
      class: "shelf-cover",
      alt: "",  // (the card says the title)
      loading: "lazy",
    });
    _scheduleThumb(img, item, seq);
    const prog = item.progress || null;
    const pct = prog && prog.total > 0 ? Math.min(100, Math.max(0, Number(prog.percent) || 0)) : 0;
    const progBar = prog && (prog.total > 1 || pct > 0)
      ? el("div", { class: "shelf-progress", title: `Page ${prog.page} of ${prog.total} (${pct}%)` },
          el("div", { class: "shelf-progress-bar", style: `width:${pct}%` }))
      : null;

    const estMin = Number(item.est_read_min) || 0;
    let subText = item.folder || "";
    if (item.status === "finished") {
      subText = "Finished · 100%";
    } else if (progBar) {
      const leftStr = estMin > 0 ? ` · ~${Math.max(1, Math.round(estMin * (100 - pct) / 100))}m left` : "";
      subText = `p. ${prog.page}/${prog.total} · ${pct}%${leftStr}`;
    } else if (estMin > 0) {
      subText = `~${estMin} min · ${item.folder}`;
    } else if (item.subfolder) {
      subText = `${item.folder} / ${item.subfolder}`;
    }

    const dismissBtn = compact
      ? el("span", {
          role: "button",
          tabIndex: 0,
          class: "continue-dismiss",
          title: `Dismiss “${item.stem}” from Continue Reading`,
          "aria-label": `Dismiss ${item.stem} from Continue Reading`,
          onclick: async (e) => {
            e.stopPropagation();
            e.preventDefault();
            try {
              await jsonApi("/api/library/progress/clear", { id: item.id });
              refreshShelf(shelfFilter.value);
            } catch (err) {
              if (typeof appToast === "function") appToast(err?.message || "Could not dismiss item");
            }
          },
          onkeydown: (e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.stopPropagation();
              e.preventDefault();
              e.currentTarget.click();
            }
          },
        }, "×")
      : null;
    const favBtn = !compact
      ? el("span", {
          role: "button",
          tabIndex: 0,
          class: item.favorite ? "shelf-fav-btn starred" : "shelf-fav-btn",
          title: item.favorite ? "Remove from Favorites" : "Add to Favorites",
          "aria-label": item.favorite ? `Unstar ${item.stem}` : `Star ${item.stem}`,
          onclick: async (e) => {
            e.stopPropagation();
            e.preventDefault();
            try {
              await jsonApi("/api/library/favorite", { id: item.id });
              refreshShelf(shelfFilter.value);
            } catch (err) {
              if (typeof appToast === "function") appToast(err?.message || "Could not update favorite");
            }
          },
          onkeydown: (e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.stopPropagation();
              e.preventDefault();
              e.currentTarget.click();
            }
          },
        }, item.favorite ? "★" : "☆")
      : null;
    const infoBtn = !compact
      ? el("span", {
          role: "button",
          tabIndex: 0,
          class: "shelf-info-btn",
          title: "Book details, metadata & EPUB/PDF export",
          "aria-label": `Details for ${item.title || item.stem}`,
          onclick: (e) => {
            e.stopPropagation();
            e.preventDefault();
            openBookDetails(item);
          },
          onkeydown: (e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.stopPropagation();
              e.preventDefault();
              openBookDetails(item);
            }
          },
        }, "ⓘ")
      : null;

    const itemTags = Array.isArray(item.tags) ? item.tags : [];
    const tagRow = !compact
      ? el("div", { class: "shelf-card-tags" },
          ...(item.series ? [el("span", { class: "shelf-series-pill" }, `${item.series}${item.series_index ? ` #${item.series_index}` : ""}`)] : []),
          ...itemTags.slice(0, 2).map((t) => el("span", { class: "shelf-tag-mini" }, t)),
          el("span", {
            role: "button",
            tabIndex: 0,
            class: "shelf-tag-edit",
            title: "Edit tags for this book",
            "aria-label": `Edit tags for ${item.stem}`,
            onclick: async (e) => {
              e.stopPropagation();
              e.preventDefault();
              const raw = window.prompt(`Tags for “${item.title || item.stem}” (comma-separated):`, itemTags.join(", "));
              if (raw === null) return;
              try {
                await jsonApi("/api/library/tags", { id: item.id, tags: raw });
                refreshShelf(shelfFilter.value);
              } catch (err) {
                if (typeof appToast === "function") appToast(err?.message || "Could not save tags");
              }
            },
            onkeydown: (e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.stopPropagation();
                e.preventDefault();
                e.currentTarget.click();
              }
            },
          }, itemTags.length ? "✎" : "+ tag"),
        )
      : null;

    return el("button", {
      type: "button",
      class: compact ? "shelf-card continue-card" : "shelf-card",
      title: item.path,
      onclick: async () => {
        try {
          await openBookInReader(item);
        } catch (err) {
          if (typeof appToast === "function") appToast(err?.message || "Could not open book");
        }
      },
    },
      dismissBtn,
      favBtn,
      infoBtn,
      el("div", { class: "shelf-thumb" }, img, el("span", { class: "shelf-badge" }, item.ext), progBar),
      el("div", { class: "shelf-card-body" },
        el("div", { class: "shelf-name" }, item.title || item.stem),
        (!compact && item.author) ? el("div", { class: "shelf-author" }, item.author) : null,
        el("div", { class: "shelf-folder" }, subText),
        tagRow,
      ),
    );
  };

  const renderShelfCards = (seq) => {
    shelfGrid.classList.toggle("list-view", listView);
    if (!lastItems.length) {
      shelfGrid.replaceChildren(el("p", { class: "start-empty" },
        lastFolders.length ? "No PDF, E-Book, or CBZ/CBR files matched." : "Add a local folder of PDFs, e-books (EPUB/FB2/MOBI), or manga to browse by cover art."));
      shelfMoreBar.hidden = true;
      return;
    }
    const shown = lastItems.slice(0, visibleLimit);
    shelfGrid.replaceChildren(...shown.map((item) => makeBookCard(item, seq)));
    if (lastItems.length > visibleLimit || lastTotalItems > shown.length) {
      const rem = Math.max(0, lastItems.length - shown.length);
      shelfMoreBar.hidden = false;
      shelfMoreBar.replaceChildren(
        el("span", { class: "shelf-more-info" }, `Showing ${shown.length} of ${lastTotalItems || lastItems.length} books`),
        ...(rem > 0 ? [el("button", {
          type: "button",
          class: "btn secondary pb-small",
          onclick: () => {
            visibleLimit += 60;
            renderShelfCards(seq);
          },
        }, `Show more (+${Math.min(60, rem)})`)] : []),
      );
    } else {
      shelfMoreBar.hidden = true;
    }
  };

  const renderControlsBar = (fmtCounts = {}) => {
    const totalAll = Number(fmtCounts.all) || 0;
    if (!totalAll && !activeFmt && !activeStatus) {
      shelfControlsBar.hidden = true;
      return;
    }
    shelfControlsBar.hidden = false;
    const fmtBtns = [
      ["", `All${totalAll ? ` (${totalAll})` : ""}`],
      ["ebook", `E-Books${fmtCounts.ebook ? ` (${fmtCounts.ebook})` : ""}`],
      ["comic", `Comics${fmtCounts.comic ? ` (${fmtCounts.comic})` : ""}`],
      ["pdf", `PDFs${fmtCounts.pdf ? ` (${fmtCounts.pdf})` : ""}`],
    ].map(([val, lbl]) => el("button", {
      type: "button",
      class: activeFmt === val ? "shelf-ctrl-pill active" : "shelf-ctrl-pill",
      onclick: () => {
        activeFmt = val;
        visibleLimit = 60;
        refreshShelf(shelfFilter.value);
      },
    }, lbl));

    const statusBtns = [
      ["", "Any status"],
      ["reading", "Reading"],
      ["unread", "Unread"],
      ["finished", "Finished"],
    ].map(([val, lbl]) => el("button", {
      type: "button",
      class: activeStatus === val ? "shelf-ctrl-pill active" : "shelf-ctrl-pill",
      onclick: () => {
        activeStatus = activeStatus === val ? "" : val;
        visibleLimit = 60;
        refreshShelf(shelfFilter.value);
      },
    }, lbl));

    const sortSel = el("select", {
      class: "shelf-sort-select",
      "aria-label": "Sort library",
      onchange: (e) => {
        activeSort = e.target.value;
        visibleLimit = 60;
        refreshShelf(shelfFilter.value);
      },
    },
      el("option", { value: "natural" }, "Sort: Folder order"),
      el("option", { value: "recent" }, "Sort: Recently read"),
      el("option", { value: "title" }, "Sort: Title A–Z"),
      el("option", { value: "author" }, "Sort: Author A–Z"),
      el("option", { value: "progress" }, "Sort: Progress"),
      el("option", { value: "size" }, "Sort: File size"),
    );
    sortSel.value = activeSort;

    const layoutBtn = el("button", {
      type: "button",
      class: "shelf-ctrl-pill",
      title: listView ? "Switch to cover grid view" : "Switch to compact list view",
      onclick: () => {
        listView = !listView;
        renderShelfCards(shelfSeq);
        renderControlsBar(fmtCounts);
      },
    }, listView ? "Grid view" : "List view");

    shelfControlsBar.replaceChildren(
      el("div", { class: "shelf-ctrl-group", role: "group", "aria-label": "Filter by format" }, ...fmtBtns),
      el("div", { class: "shelf-ctrl-group", role: "group", "aria-label": "Filter by reading status" }, ...statusBtns),
      el("div", { class: "shelf-ctrl-right" }, sortSel, layoutBtn),
    );
  };

  const refreshShelf = async (q = "") => {
    const seq = ++shelfSeq;
    try {
      const qs = new URLSearchParams();
      if (q) qs.set("q", q);
      if (activeTag) qs.set("tag", activeTag);
      if (favOnly) qs.set("favorite", "1");
      if (activeFmt) qs.set("fmt", activeFmt);
      if (activeStatus) qs.set("status", activeStatus);
      if (activeSort && activeSort !== "natural") qs.set("sort", activeSort);
      const queryStr = qs.toString();
      const data = await (await api(`/api/library${queryStr ? `?${queryStr}` : ""}`)).json();
      if (seq !== shelfSeq || !inHome()) return;
      _resetThumbLoader();
      const recent = data.recent || [];
      if (recent.length && !q && !activeTag && !favOnly && !activeFmt && !activeStatus) {
        continueSec.hidden = false;
        continueGrid.replaceChildren(...recent.slice(0, 8).map((item) => makeBookCard(item, seq, { compact: true })));
      } else {
        continueSec.hidden = true;
        continueGrid.replaceChildren();
      }
      const folders = data.folders || [];
      lastFolders = folders;
      shelfFoldersBar.replaceChildren(...folders.map((f) => {
        const chip = el("span", { class: "shelf-chip", title: f }, f.split(/[\\/]/).filter(Boolean).pop() || f);
        const rm = el("button", { type: "button", title: `Remove ${f}`, onclick: async () => {
          try {
            await jsonApi("/api/library/folder", { action: "remove", path: f });
            refreshShelf(shelfFilter.value);
          } catch (err) {
            if (typeof appToast === "function") appToast(err?.message || "Could not remove folder");
          }
        } }, "×");
        chip.append(rm);
        return chip;
      }));
      const allTags = data.all_tags || [];
      const favCount = Number(data.favorites_count) || 0;
      if (allTags.length || favCount > 0 || favOnly || activeTag) {
        shelfTagsBar.hidden = false;
        const pills = [
          el("button", {
            type: "button",
            class: (!favOnly && !activeTag) ? "shelf-tag-pill active" : "shelf-tag-pill",
            onclick: () => { favOnly = false; activeTag = ""; visibleLimit = 60; refreshShelf(shelfFilter.value); },
          }, "All tags"),
        ];
        if (favCount > 0 || favOnly) {
          pills.push(el("button", {
            type: "button",
            class: favOnly ? "shelf-tag-pill active" : "shelf-tag-pill",
            onclick: () => { favOnly = !favOnly; activeTag = ""; visibleLimit = 60; refreshShelf(shelfFilter.value); },
          }, `★ Favorites (${favCount})`));
        }
        for (const t of allTags) {
          pills.push(el("button", {
            type: "button",
            class: activeTag === t.name ? "shelf-tag-pill active" : "shelf-tag-pill",
            onclick: () => { favOnly = false; activeTag = activeTag === t.name ? "" : t.name; visibleLimit = 60; refreshShelf(shelfFilter.value); },
          }, `${t.name} (${t.count})`));
        }
        shelfTagsBar.replaceChildren(...pills);
      } else {
        shelfTagsBar.hidden = true;
        shelfTagsBar.replaceChildren();
      }
      renderControlsBar(data.format_counts || {});
      lastItems = data.items || [];
      lastTotalItems = Number(data.total_items ?? lastItems.length);
      renderShelfCards(seq);
      refreshIndexStatus();
    } catch { /* library optional */ }
  };
  const continueClearBtn = el("button", {
    type: "button",
    class: "continue-clear-btn",
    title: "Clear all items from Continue Reading",
    onclick: async () => {
      try {
        await jsonApi("/api/library/progress/clear", { all: true });
        refreshShelf(shelfFilter.value);
      } catch (err) {
        if (typeof appToast === "function") appToast(err?.message || "Could not clear Continue Reading");
      }
    },
  }, "Clear all");
  const continueSec = el("section", { class: "start-sec continue-sec", "aria-label": "Continue reading", hidden: true },
    el("div", { class: "continue-head" },
      el("span", { class: "lbl" }, "Continue Reading"),
      continueClearBtn,
    ),
    continueGrid,
  );
  addFolderBtn.addEventListener("click", async () => {
    let picked = "";
    try {
      if (window.pywebview?.api?.pick_folder) picked = await window.pywebview.api.pick_folder();
    } catch { picked = ""; }
    if (!picked) picked = window.prompt("Enter full path to a folder of PDFs, EPUB/FB2/MOBI e-books, or CBZ/CBR manga:") || "";
    if (!picked.trim()) return;
    try {
      await jsonApi("/api/library/folder", { action: "add", path: picked.trim() });
      await refreshShelf(shelfFilter.value);
    } catch (err) {
      showError(err?.message || String(err));
    }
  });
  let shelfFullText = false;
  const shelfSearchList = el("div", { class: "shelf-search-list", hidden: true });
  const shelfFullTextBtn = el("button", {
    type: "button",
    class: "btn secondary pb-small shelf-search-toggle",
    "aria-pressed": "false",
    title: "Search inside the text of all PDFs and E-Books in your Bookshelf",
  }, "Inside text");
  const runShelfSearch = async (q) => {
    const seq = ++shelfSeq;
    const trimmed = String(q || "").trim();
    if (trimmed.length < 2) {
      shelfSearchList.replaceChildren(el("p", { class: "start-empty" }, "Type at least 2 characters to search inside all PDFs & E-Books in your Bookshelf."));
      return;
    }
    shelfSearchList.replaceChildren(el("p", { class: "start-empty" }, `Searching inside books for “${trimmed}”…`));
    try {
      const data = await (await api(`/api/library/search?q=${encodeURIComponent(trimmed)}`)).json();
      if (seq !== shelfSeq || !inHome() || !shelfFullText) return;
      const hits = data.results || [];
      if (!hits.length) {
        shelfSearchList.replaceChildren(el("p", { class: "start-empty" },
          `No matches found for “${trimmed}” across ${plural(data.scanned_books || 0, "book")}.`));
        return;
      }
      shelfSearchList.replaceChildren(
        el("p", { class: "shelf-search-meta" },
          `${plural(hits.length, "match")} across ${plural(data.scanned_books || 0, "book")}${data.truncated ? " (showing first results)" : ""}`),
        ...hits.map((hit) => el("button", {
          type: "button",
          class: "shelf-search-hit",
          title: hit.path,
          onclick: async () => {
            try {
              const opened = await jsonApi("/api/library/open", { id: hit.id });
              if (opened?.id) {
                const isEbookBook = !!opened.is_ebook || _EBOOK_EXTS.has(String(hit.ext || "").toUpperCase());
                await openInReaderById([opened.id], {
                  page: hit.page,
                  find: trimmed,
                  ...(isEbookBook ? { openEbookView: true, ebookPos: { chapter: Math.max(0, hit.page - 1), ratio: 0 } } : {}),
                });
              }
            } catch (err) {
              if (typeof appToast === "function") appToast(err?.message || "Could not open book");
            }
          },
        },
          el("div", { class: "shelf-search-top" },
            el("span", { class: "shelf-search-title" }, hit.stem),
            el("span", { class: "shelf-search-badge" }, `${hit.ext} · ${_EBOOK_EXTS.has(String(hit.ext || "").toUpperCase()) ? "ch." : "p."} ${hit.page}`),
          ),
          el("div", { class: "shelf-search-snip" },
            hit.before || "",
            el("mark", {}, hit.match || trimmed),
            hit.after || "",
          ),
        )),
      );
    } catch (err) {
      if (seq === shelfSeq) shelfSearchList.replaceChildren(el("p", { class: "start-empty" }, err?.message || "Search failed."));
    }
  };
  shelfFullTextBtn.addEventListener("click", () => {
    shelfFullText = !shelfFullText;
    shelfFullTextBtn.setAttribute("aria-pressed", String(shelfFullText));
    shelfFullTextBtn.classList.toggle("active", shelfFullText);
    shelfFilter.placeholder = shelfFullText ? "Search text inside all books…" : "Filter library…";
    shelfGrid.hidden = shelfFullText;
    shelfMoreBar.hidden = shelfFullText || lastItems.length <= visibleLimit;
    shelfSearchList.hidden = !shelfFullText;
    if (shelfFullText) runShelfSearch(shelfFilter.value);
    else refreshShelf(shelfFilter.value);
    shelfFilter.focus();
  });
  const shelfAskBox = el("div", { class: "shelf-ask-box", hidden: true });
  const shelfAskBtn = el("button", {
    type: "button",
    class: "btn secondary pb-small",
    title: "Ask your local LLM a question grounded across all PDFs and E-Books in your Bookshelf",
  }, "Ask AI");
  const runShelfAsk = async (question) => {
    const q = String(question || "").trim();
    if (q.length < 2) {
      shelfFilter.focus();
      if (typeof appToast === "function") appToast("Type a question in the Bookshelf box first, then click Ask AI.");
      return;
    }
    shelfAskBox.hidden = false;
    shelfAskBox.replaceChildren(el("p", { class: "start-empty" }, `Searching Bookshelf & asking local AI about “${q}”…`));
    try {
      const data = await jsonApi("/api/library/ask", { query: q, top_k: 6 });
      if (!inHome()) return;
      const cites = data.citations || [];
      const citeBar = cites.length
        ? el("div", { class: "shelf-ask-cites" },
            ...cites.map((c) => el("button", {
              type: "button",
              class: "shelf-cite-chip",
              title: c.snippet || c.name,
              onclick: async () => {
                try {
                  const opened = await jsonApi("/api/library/open", { id: c.id });
                  if (opened?.id) await openInReaderById([opened.id], { page: c.page });
                } catch (err) {
                  if (typeof appToast === "function") appToast(err?.message || "Could not open source");
                }
              },
            }, `[${c.num}] ${c.stem} · p. ${c.page}`)))
        : null;
      const closeBtn = el("button", {
        type: "button",
        class: "btn secondary pb-small",
        onclick: () => { shelfAskBox.hidden = true; },
      }, "Close");
      const nodes = [
        el("div", { class: "shelf-ask-head" },
          el("span", { class: "shelf-ask-title" },
            data.model ? `Bookshelf AI (${data.model})` : "Bookshelf AI"),
          closeBtn,
        ),
        el("div", { class: "shelf-ask-answer" }, String(data.answer || "")),
      ];
      if (citeBar) nodes.push(citeBar);
      shelfAskBox.replaceChildren(...nodes);
    } catch (err) {
      shelfAskBox.replaceChildren(el("p", { class: "start-empty" },
        `Bookshelf AI failed: ${err?.message || err}`));
    }
  };
  shelfAskBtn.addEventListener("click", () => runShelfAsk(shelfFilter.value));
  let shelfTimer = null;
  shelfFilter.addEventListener("input", () => {
    clearTimeout(shelfTimer);
    visibleLimit = 60;
    shelfTimer = setTimeout(() => {
      if (shelfFullText) runShelfSearch(shelfFilter.value);
      else refreshShelf(shelfFilter.value);
    }, shelfFullText ? 300 : 160);
  });
  shelfFilter.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    clearTimeout(shelfTimer);
    if (e.shiftKey) {
      runShelfAsk(shelfFilter.value);
    } else if (shelfFullText) {
      runShelfSearch(shelfFilter.value);
    } else {
      visibleLimit = 60;
      refreshShelf(shelfFilter.value);
    }
  });
  const phonePairBtn = el("button", {
    type: "button",
    class: "btn secondary pb-small",
    title: "Scan pages with your phone's camera and send files to this computer over your Wi-Fi",
    onclick: () => connectPhone().catch((err) => appToast(err?.message || "Could not open Connect Phone")),
  }, "Connect Phone");
  const autoTagBtn = el("button", {
    type: "button",
    class: "btn secondary pb-small",
    title: "Automatically categorize books in your Bookshelf offline (Embedded subjects, Comics, Invoices, Textbooks, Research Papers, Manuals)",
    onclick: async () => {
      autoTagBtn.disabled = true;
      const prev = autoTagBtn.textContent;
      autoTagBtn.textContent = "Tagging…";
      try {
        const res = await jsonApi("/api/library/auto-tag", {});
        await refreshShelf(shelfFilter.value);
        if (typeof appToast === "function") {
          const n = Number(res.tagged_books) || 0;
          appToast(n ? `Auto-tagged ${n} book${n === 1 ? "" : "s"}.` : "All books are already tagged.");
        }
      } catch (err) {
        if (typeof appToast === "function") appToast(err?.message || "Auto-tag failed");
      } finally {
        autoTagBtn.textContent = prev;
        autoTagBtn.disabled = false;
      }
    },
  }, "Auto-Tag");
  const shelfSection = el("section", { class: "start-sec shelf-sec", "aria-label": "Bookshelf library" },
    el("div", { class: "shelf-head" },
      el("span", { class: "lbl" }, "Bookshelf"),
      shelfIndexBadge,
      shelfFilter,
      shelfFullTextBtn,
      shelfAskBtn,
      autoTagBtn,
      phonePairBtn,
      addFolderBtn,
    ),
    shelfFoldersBar,
    shelfControlsBar,
    shelfTagsBar,
    shelfAskBox,
    shelfGrid,
    shelfMoreBar,
    shelfSearchList,
  );
  return { continueSec, shelfSection, refreshShelf };
}
