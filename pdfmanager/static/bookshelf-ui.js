/* Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE. */
// Continue Reading strip + Visual Cover-Art Bookshelf UI builder.

/* global api, jsonApi, el, plural, showError, appToast */

const MAX_THUMB_CACHE = 120;
const MAX_CONCURRENT_THUMBS = 4;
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

function buildBookshelfSection({ inHome, openInReaderById } = {}) {
  const continueGrid = el("div", { class: "continue-grid" });
  const shelfGrid = el("div", { class: "shelf-grid" });
  const shelfFilter = el("input", { type: "search", class: "shelf-filter", placeholder: "Filter library…", "aria-label": "Filter bookshelf" });
  const addFolderBtn = el("button", { type: "button", class: "btn secondary pb-small" }, "+ Add folder");
  const shelfFoldersBar = el("div", { class: "shelf-folders" });
  let shelfSeq = 0;
  let _thumbObserver = null;
  let _thumbQueue = [];
  let _thumbActive = 0;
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
  let activeTag = "";
  let favOnly = false;
  const shelfTagsBar = el("div", { class: "shelf-tags-bar", hidden: true });
  const makeBookCard = (item, seq, { compact = false } = {}) => {
    const img = el("img", {
      class: "shelf-cover",
      alt: item.stem,
      loading: "lazy",
    });
    _scheduleThumb(img, item, seq);
    const prog = item.progress || null;
    const pct = prog && prog.total > 0 ? Math.min(100, Math.max(0, Number(prog.percent) || 0)) : 0;
    const progBar = prog && prog.total > 0
      ? el("div", { class: "shelf-progress", title: `Page ${prog.page} of ${prog.total} (${pct}%)` },
          el("div", { class: "shelf-progress-bar", style: `width:${pct}%` }))
      : null;
    const subText = prog && prog.total > 0
      ? `p. ${prog.page}/${prog.total} · ${pct}%`
      : item.folder;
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
    const itemTags = Array.isArray(item.tags) ? item.tags : [];
    const tagRow = !compact
      ? el("div", { class: "shelf-card-tags" },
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
              const raw = window.prompt(`Tags for “${item.stem}” (comma-separated):`, itemTags.join(", "));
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
          const opened = await jsonApi("/api/library/open", { id: item.id });
          if (opened?.id) {
            const p = opened.progress || prog;
            const goto = p && p.page > 0 ? {
              page: p.page,
              scale: p.zoom || undefined,
              rtl: typeof p.rtl === "boolean" ? p.rtl : undefined,
              spread: typeof p.spread === "boolean" ? p.spread : undefined,
            } : null;
            await openInReaderById([opened.id], goto);
          }
        } catch (err) {
          if (typeof appToast === "function") appToast(err?.message || "Could not open book");
        }
      },
    },
      dismissBtn,
      favBtn,
      el("div", { class: "shelf-thumb" }, img, el("span", { class: "shelf-badge" }, item.ext), progBar),
      el("div", { class: "shelf-name" }, item.stem),
      el("div", { class: "shelf-folder" }, subText),
      tagRow,
    );
  };
  const refreshShelf = async (q = "") => {
    const seq = ++shelfSeq;
    try {
      const qs = new URLSearchParams();
      if (q) qs.set("q", q);
      if (activeTag) qs.set("tag", activeTag);
      if (favOnly) qs.set("favorite", "1");
      const queryStr = qs.toString();
      const data = await (await api(`/api/library${queryStr ? `?${queryStr}` : ""}`)).json();
      if (seq !== shelfSeq || !inHome()) return;
      _resetThumbLoader();
      const recent = data.recent || [];
      if (recent.length && !q && !activeTag && !favOnly) {
        continueSec.hidden = false;
        continueGrid.replaceChildren(...recent.slice(0, 8).map((item) => makeBookCard(item, seq, { compact: true })));
      } else {
        continueSec.hidden = true;
        continueGrid.replaceChildren();
      }
      const folders = data.folders || [];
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
            onclick: () => { favOnly = false; activeTag = ""; refreshShelf(shelfFilter.value); },
          }, "All"),
        ];
        if (favCount > 0 || favOnly) {
          pills.push(el("button", {
            type: "button",
            class: favOnly ? "shelf-tag-pill active" : "shelf-tag-pill",
            onclick: () => { favOnly = !favOnly; activeTag = ""; refreshShelf(shelfFilter.value); },
          }, `★ Favorites (${favCount})`));
        }
        for (const t of allTags) {
          pills.push(el("button", {
            type: "button",
            class: activeTag === t.name ? "shelf-tag-pill active" : "shelf-tag-pill",
            onclick: () => { favOnly = false; activeTag = activeTag === t.name ? "" : t.name; refreshShelf(shelfFilter.value); },
          }, `${t.name} (${t.count})`));
        }
        shelfTagsBar.replaceChildren(...pills);
      } else {
        shelfTagsBar.hidden = true;
        shelfTagsBar.replaceChildren();
      }
      const items = data.items || [];
      if (!items.length) {
        shelfGrid.replaceChildren(el("p", { class: "start-empty" },
          folders.length ? "No PDF, EPUB, or CBZ/CBR files matched." : "Add a local folder of PDFs, e-books, or manga to browse by cover art."));
        refreshIndexStatus();
        return;
      }
      shelfGrid.replaceChildren(...items.slice(0, 60).map((item) => makeBookCard(item, seq)));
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
    if (!picked) picked = window.prompt("Enter full path to a folder of PDFs, EPUBs, or CBZ/CBR manga:") || "";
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
    title: "Search inside the text of all PDFs and EPUBs in your Bookshelf",
  }, "Inside text");
  const runShelfSearch = async (q) => {
    const seq = ++shelfSeq;
    const trimmed = String(q || "").trim();
    if (trimmed.length < 2) {
      shelfSearchList.replaceChildren(el("p", { class: "start-empty" }, "Type at least 2 characters to search inside all PDFs & EPUBs in your Bookshelf."));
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
              if (opened?.id) await openInReaderById([opened.id], { page: hit.page, find: trimmed });
            } catch (err) {
              if (typeof appToast === "function") appToast(err?.message || "Could not open book");
            }
          },
        },
          el("div", { class: "shelf-search-top" },
            el("span", { class: "shelf-search-title" }, hit.stem),
            el("span", { class: "shelf-search-badge" }, `${hit.ext} · p. ${hit.page}`),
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
    shelfSearchList.hidden = !shelfFullText;
    if (shelfFullText) runShelfSearch(shelfFilter.value);
    else refreshShelf(shelfFilter.value);
    shelfFilter.focus();
  });
  const shelfAskBox = el("div", { class: "shelf-ask-box", hidden: true });
  const shelfAskBtn = el("button", {
    type: "button",
    class: "btn secondary pb-small",
    title: "Ask your local LLM a question grounded across all PDFs and EPUBs in your Bookshelf",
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
      refreshShelf(shelfFilter.value);
    }
  });
  const phonePairBtn = el("button", {
    type: "button",
    class: "btn secondary pb-small",
    title: "Pair your phone via QR code for wireless camera scanning and file drop over local Wi-Fi",
    onclick: async () => {
      try {
        const info = await (await api("/api/companion/info")).json();
        const qrBlob = await (await api("/api/companion/qr")).blob();
        const qrUrl = URL.createObjectURL(qrBlob);
        const modal = el("dialog", { class: "qr-pair-modal" });
        const close = () => {
          URL.revokeObjectURL(qrUrl);
          modal.close();
          modal.remove();
        };
        const urlBox = el("input", { type: "text", class: "qr-url-input", value: info.mobile_drop_url || info.url || "", readOnly: true });
        modal.append(
          el("div", { class: "qr-pair-head" },
            el("strong", {}, "Connect Phone (Wireless Scanner & File Drop)"),
            el("button", { type: "button", class: "btn secondary pb-small", onclick: close }, "Close"),
          ),
          el("p", { class: "qr-pair-note" },
            info.lan_enabled
              ? "Scan this QR code with your phone camera on the same Wi-Fi network — no app install needed."
              : "LAN mode is currently off (localhost only). Launch ZPDF with `zpdf gui --lan` so phones on your Wi-Fi can connect."),
          el("div", { class: "qr-img-wrap" }, el("img", { src: qrUrl, alt: "Phone companion QR code", width: 220, height: 220 })),
          el("div", { class: "qr-url-row" },
            urlBox,
            el("button", { type: "button", class: "btn secondary pb-small", onclick: async () => {
              try {
                await navigator.clipboard.writeText(urlBox.value);
                if (typeof appToast === "function") appToast("Copied phone companion URL.");
              } catch {}
            } }, "Copy"),
          ),
        );
        modal.addEventListener("cancel", (e) => { e.preventDefault(); close(); });
        document.body.append(modal);
        modal.showModal();
      } catch (err) {
        if (typeof appToast === "function") appToast(err?.message || "Could not load QR pairing info");
      }
    },
  }, "Connect Phone");
  const autoTagBtn = el("button", {
    type: "button",
    class: "btn secondary pb-small",
    title: "Automatically categorize books in your Bookshelf offline (Contracts, Invoices, Manga, Textbooks, Research Papers, Manuals)",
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
    shelfTagsBar,
    shelfAskBox,
    shelfGrid,
    shelfSearchList,
  );
  return { continueSec, shelfSection, refreshShelf };
}
