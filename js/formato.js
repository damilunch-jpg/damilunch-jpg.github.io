/* Formattazione condivisa: il database conserva i marcatori, la pagina mostra solo HTML ammesso. */
(function () {
  function escapeHtml(testo) {
    return String(testo == null ? "" : testo)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function hrefSicuro(url) {
    var valore = String(url || "").replace(/^\s+|\s+$/g, "");
    if (!/^https?:\/\//i.test(valore)) return "";
    if (/[\u0000-\u001f\s<>"']/.test(valore)) return "";
    try {
      var letto = new URL(valore);
      if (letto.protocol !== "http:" && letto.protocol !== "https:") return "";
      return letto.href;
    } catch (e) {
      return "";
    }
  }

  function testoConLink(segmento, dentroLink) {
    var src = String(segmento || "");
    if (!src) return "";
    if (dentroLink) return escapeHtml(src);
    var re = /https?:\/\/[^\s<]+/gi;
    var out = "";
    var ultimo = 0;
    var trovato;
    while ((trovato = re.exec(src))) {
      out += escapeHtml(src.slice(ultimo, trovato.index));
      var intero = trovato[0];
      var pulito = intero.replace(/[.,;:!?)]+$/g, "");
      var resto = intero.slice(pulito.length);
      var href = hrefSicuro(pulito);
      if (href) {
        out += '<a href="' + escapeHtml(href) + '" target="_blank" rel="noopener noreferrer nofollow">' + escapeHtml(pulito) + "</a>";
        out += escapeHtml(resto);
      } else {
        out += escapeHtml(intero);
      }
      ultimo = trovato.index + intero.length;
    }
    out += escapeHtml(src.slice(ultimo));
    return out;
  }

  function prossimoMarcatore(src, da) {
    var candidati = [
      { tipo: "bold", segno: "**", pos: src.indexOf("**", da) },
      { tipo: "p", segno: "[p]", pos: src.indexOf("[p]", da) },
      { tipo: "g", segno: "[g]", pos: src.indexOf("[g]", da) },
      { tipo: "t", segno: "[t]", pos: src.indexOf("[t]", da) },
      { tipo: "link", segno: "[link:", pos: src.indexOf("[link:", da) }
    ];
    var scelto = null;
    candidati.forEach(function (candidato) {
      if (candidato.pos < 0) return;
      if (!scelto || candidato.pos < scelto.pos) scelto = candidato;
    });
    return scelto;
  }

  function rendiParte(src, dentroLink) {
    var html = "";
    var i = 0;
    while (i < src.length) {
      var next = prossimoMarcatore(src, i);
      if (!next) {
        html += testoConLink(src.slice(i), dentroLink);
        break;
      }
      html += testoConLink(src.slice(i, next.inizio || next.pos), dentroLink);
      var inizio = next.pos;
      if (next.tipo === "bold") {
        var fineGrassetto = src.indexOf("**", inizio + 2);
        if (fineGrassetto < 0) {
          html += testoConLink(src.slice(inizio, inizio + 2), dentroLink);
          i = inizio + 2;
          continue;
        }
        html += "<strong>" + rendiParte(src.slice(inizio + 2, fineGrassetto), dentroLink) + "</strong>";
        i = fineGrassetto + 2;
      } else if (next.tipo === "p" || next.tipo === "g" || next.tipo === "t") {
        var chiuso = next.tipo === "p" ? "[/p]" : next.tipo === "g" ? "[/g]" : "[/t]";
        var fineBlocco = src.indexOf(chiuso, inizio + next.segno.length);
        if (fineBlocco < 0) {
          html += testoConLink(src.slice(inizio, inizio + next.segno.length), dentroLink);
          i = inizio + next.segno.length;
          continue;
        }
        var classe = next.tipo === "p" ? "forum-piccolo" : next.tipo === "g" ? "forum-grande" : "forum-titolo";
        html += '<span class="' + classe + '">' + rendiParte(src.slice(inizio + next.segno.length, fineBlocco), dentroLink) + "</span>";
        i = fineBlocco + chiuso.length;
      } else {
        var fineUrl = src.indexOf("]", inizio + 6);
        var fineLink = fineUrl >= 0 ? src.indexOf("[/link]", fineUrl + 1) : -1;
        if (fineUrl < 0 || fineLink < 0) {
          html += testoConLink(src.slice(inizio, inizio + 6), dentroLink);
          i = inizio + 6;
          continue;
        }
        var href = hrefSicuro(src.slice(inizio + 6, fineUrl));
        var interno = rendiParte(src.slice(fineUrl + 1, fineLink), true);
        if (href) {
          html += '<a href="' + escapeHtml(href) + '" target="_blank" rel="noopener noreferrer nofollow">' + interno + "</a>";
        } else {
          html += testoConLink(src.slice(inizio, fineLink + 7), dentroLink);
        }
        i = fineLink + 7;
      }
    }
    return html;
  }

  function formattaMessaggio(testo) {
    return rendiParte(String(testo == null ? "" : testo).replace(/\r\n/g, "\n"), false);
  }

  function nodoInMarcatori(nodo) {
    if (!nodo) return "";
    if (nodo.nodeType === 3) return nodo.nodeValue || "";
    if (nodo.nodeType !== 1) return "";
    var nome = nodo.tagName.toLowerCase();
    if (nome === "br") return "\n";
    var interno = "";
    nodo.childNodes.forEach(function (figlio) { interno += nodoInMarcatori(figlio); });
    if (nome === "strong" || nome === "b") return "**" + interno + "**";
    if (nome === "span") {
      var cls = String(nodo.className || "");
      if (cls.indexOf("forum-titolo") !== -1) return "[t]" + interno + "[/t]";
      if (cls.indexOf("forum-grande") !== -1) return "[g]" + interno + "[/g]";
      if (cls.indexOf("forum-piccolo") !== -1) return "[p]" + interno + "[/p]";
      return interno;
    }
    if (nome === "a") {
      var href = hrefSicuro(nodo.getAttribute("href") || "");
      if (!href) return interno;
      return "[link:" + href + "]" + interno + "[/link]";
    }
    if (nome === "li") return "- " + interno.replace(/\s+$/g, "") + "\n";
    if (nome === "h1" || nome === "h2" || nome === "h3") return "[t]" + interno + "[/t]\n";
    if (nome === "p" || nome === "div") return interno.replace(/\n+$/g, "") + "\n";
    return interno;
  }

  function leggiEditor(id) {
    var el = document.getElementById(id);
    if (!el) return "";
    return nodoInMarcatori(el).replace(/^\s+|\s+$/g, "").replace(/\n{3,}/g, "\n\n");
  }

  function dimensioneDaNodo(nodo, nome) {
    if (nome === "h1" || nome === "h2" || nome === "h3") return "forum-titolo";
    var style = String(nodo.getAttribute && nodo.getAttribute("style") || "");
    var px = /font-size\s*:\s*([0-9.]+)\s*px/i.exec(style);
    if (px) {
      var nPx = parseFloat(px[1]);
      if (nPx <= 13) return "forum-piccolo";
      if (nPx >= 20) return "forum-grande";
    }
    var pt = /font-size\s*:\s*([0-9.]+)\s*pt/i.exec(style);
    if (pt) {
      var nPt = parseFloat(pt[1]);
      if (nPt <= 10) return "forum-piccolo";
      if (nPt >= 16) return "forum-grande";
    }
    if (/font-size\s*:\s*(x-small|small|smaller)\b/i.test(style)) return "forum-piccolo";
    if (/font-size\s*:\s*(large|x-large|xx-large|larger)\b/i.test(style)) return "forum-grande";
    if (nome === "font") {
      var size = parseInt(nodo.getAttribute("size") || "", 10);
      if (size && size <= 2) return "forum-piccolo";
      if (size >= 5) return "forum-grande";
    }
    return "";
  }

  function eGrassetto(nodo, nome) {
    if (nome === "b" || nome === "strong") return true;
    var style = String(nodo.getAttribute && nodo.getAttribute("style") || "");
    return /font-weight\s*:\s*(bold|bolder|[6-9]00)\b/i.test(style);
  }

  function contenitoreInline(nodo, nome, out) {
    var destinazione = out;
    if (nome === "a") {
      var href = hrefSicuro(nodo.getAttribute("href") || "");
      if (href) {
        var link = document.createElement("a");
        link.setAttribute("href", href);
        link.setAttribute("target", "_blank");
        link.setAttribute("rel", "noopener noreferrer nofollow");
        out.appendChild(link);
        destinazione = link;
      }
    }
    var dimensione = dimensioneDaNodo(nodo, nome);
    if (dimensione) {
      var span = document.createElement("span");
      span.className = dimensione;
      destinazione.appendChild(span);
      destinazione = span;
    }
    if (eGrassetto(nodo, nome)) {
      var strong = document.createElement("strong");
      destinazione.appendChild(strong);
      destinazione = strong;
    }
    return destinazione;
  }

  function sanificaNodo(nodo, out, inElenco) {
    if (!nodo || !out) return;
    if (nodo.nodeType === 3) {
      out.appendChild(document.createTextNode(nodo.nodeValue || ""));
      return;
    }
    if (nodo.nodeType !== 1) return;
    var nome = nodo.tagName.toLowerCase();
    if (nome === "script" || nome === "style" || nome === "meta" || nome === "link" || nome === "iframe" || nome === "object" || nome === "img") return;
    if (nome === "br") {
      out.appendChild(document.createElement("br"));
      return;
    }
    var blocco = nome === "p" || nome === "div" || nome === "tr" || nome === "blockquote" || nome === "li" || nome === "h1" || nome === "h2" || nome === "h3";
    if (blocco) {
      var pezzo = document.createDocumentFragment();
      var dentro = contenitoreInline(nodo, nome, pezzo);
      if (nome === "li") out.appendChild(document.createTextNode("- "));
      nodo.childNodes.forEach(function (figlio) { sanificaNodo(figlio, dentro, inElenco || nome === "li"); });
      out.appendChild(pezzo);
      if (!inElenco) out.appendChild(document.createElement("br"));
      return;
    }
    var destinazione = contenitoreInline(nodo, nome, out);
    nodo.childNodes.forEach(function (figlio) { sanificaNodo(figlio, destinazione, inElenco); });
  }

  function frammentoDaTesto(plain) {
    var frag = document.createDocumentFragment();
    String(plain || "").replace(/\r\n/g, "\n").split("\n").forEach(function (riga, indice) {
      if (indice) frag.appendChild(document.createElement("br"));
      frag.appendChild(document.createTextNode(riga));
    });
    return frag;
  }

  function frammentoDaHtml(html) {
    var doc = new DOMParser().parseFromString(String(html || ""), "text/html");
    var frag = document.createDocumentFragment();
    if (doc.body) sanificaNodo(doc.body, frag, false);
    return frag;
  }

  function inserisciFrammento(editor, nodo) {
    var frag = nodo;
    if (nodo && nodo.nodeType === 1) {
      frag = document.createDocumentFragment();
      frag.appendChild(nodo);
    }
    var sel = window.getSelection();
    var range;
    if (sel && sel.rangeCount && editor.contains(sel.anchorNode)) {
      range = sel.getRangeAt(0);
      range.deleteContents();
    } else {
      range = document.createRange();
      range.selectNodeContents(editor);
      range.collapse(false);
    }
    var ultimo = frag.lastChild;
    range.insertNode(frag);
    if (ultimo && sel) {
      range.setStartAfter(ultimo);
      range.collapse(true);
      sel.removeAllRanges();
      sel.addRange(range);
    }
    editor.focus();
  }

  function sistemaLink(editor) {
    editor.querySelectorAll("a").forEach(function (link) {
      var href = hrefSicuro(link.getAttribute("href") || "");
      if (!href) {
        var testo = document.createTextNode(link.textContent || "");
        link.parentNode.replaceChild(testo, link);
        return;
      }
      link.setAttribute("href", href);
      link.setAttribute("target", "_blank");
      link.setAttribute("rel", "noopener noreferrer nofollow");
      link.removeAttribute("style");
    });
  }

  function editorMessaggio(id) {
    return '<div class="forum-strumenti" role="toolbar" aria-label="Formattazione" data-editor="' + id + '">' +
      '<button type="button" data-fmt="bold">B</button>' +
      '<label class="forum-strumento-size">Dimensione <select data-fmt="size">' +
      '<option value="azione">Normale</option>' +
      '<option value="forum-piccolo">Piccolo</option>' +
      '<option value="forum-grande">Grande</option>' +
      '<option value="forum-titolo">Titolo</option>' +
      "</select></label>" +
      '<button type="button" data-fmt="link">Link</button>' +
      '<button type="button" class="secondario" data-fmt="anteprima">Anteprima</button>' +
      "</div>" +
      '<p class="forum-aiuto">B per il grassetto, il menu per piccolo, grande o titolo, Link sul testo selezionato. Se incolli da Word, da una pagina o da un\'email restano grassetto, dimensioni, titoli, link, a capo ed elenchi.</p>' +
      '<div id="' + id + '" class="forum-scrivi" contenteditable="true" role="textbox" aria-multiline="true" aria-label="Messaggio"></div>' +
      '<div class="forum-anteprima" hidden></div>';
  }

  function avvolgiSelezione(editor, classe) {
    editor.focus();
    var sel = window.getSelection();
    if (!sel || !sel.rangeCount || !editor.contains(sel.anchorNode)) return;
    var range = sel.getRangeAt(0);
    if (!classe) {
      var parent = range.commonAncestorContainer.nodeType === 1 ? range.commonAncestorContainer : range.commonAncestorContainer.parentElement;
      while (parent && parent !== editor) {
        if (parent.classList && (parent.classList.contains("forum-piccolo") || parent.classList.contains("forum-grande") || parent.classList.contains("forum-titolo"))) {
          var genitore = parent.parentNode;
          while (parent.firstChild) genitore.insertBefore(parent.firstChild, parent);
          genitore.removeChild(parent);
          return;
        }
        parent = parent.parentElement;
      }
      return;
    }
    if (range.collapsed) return;
    var span = document.createElement("span");
    span.className = classe;
    try {
      range.surroundContents(span);
    } catch (e) {
      span.appendChild(range.extractContents());
      range.insertNode(span);
    }
  }

  function collegaEditor(id) {
    var editor = document.getElementById(id);
    var barra = document.querySelector('.forum-strumenti[data-editor="' + id + '"]');
    if (!editor || !barra) return;
    editor.addEventListener("paste", function (ev) {
      var dati = ev.clipboardData || window.clipboardData;
      if (!dati) return;
      var html = dati.getData("text/html");
      var plain = dati.getData("text/plain");
      if (!html && !plain) return;
      ev.preventDefault();
      var frag = html ? frammentoDaHtml(html) : frammentoDaTesto(plain);
      if (html && !frag.textContent && plain) frag = frammentoDaTesto(plain);
      inserisciFrammento(editor, frag);
      sistemaLink(editor);
    });
    barra.querySelectorAll("button[data-fmt]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var azione = btn.getAttribute("data-fmt");
        if (azione === "bold") {
          editor.focus();
          document.execCommand("bold", false, null);
          return;
        }
        if (azione === "link") {
          var sel = window.getSelection();
          var selezionato = sel && !sel.isCollapsed && editor.contains(sel.anchorNode);
          var url = window.prompt("Indirizzo del link (http o https)");
          if (!url) return;
          var href = hrefSicuro(String(url).replace(/^\s+|\s+$/g, ""));
          if (!href) {
            window.alert("Il link deve iniziare con http:// o https://.");
            return;
          }
          editor.focus();
          if (!selezionato) {
            var testo = window.prompt("Testo del link", href);
            if (!testo) return;
            var link = document.createElement("a");
            link.setAttribute("href", href);
            link.setAttribute("target", "_blank");
            link.setAttribute("rel", "noopener noreferrer nofollow");
            link.textContent = testo;
            inserisciFrammento(editor, link);
          } else {
            document.execCommand("createLink", false, href);
          }
          sistemaLink(editor);
          return;
        }
        if (azione === "anteprima") {
          var box = barra.parentElement.querySelector(".forum-anteprima");
          if (!box) return;
          box.hidden = !box.hidden;
          if (!box.hidden) box.innerHTML = '<div class="forum-testo">' + formattaMessaggio(leggiEditor(id)) + "</div>";
        }
      });
    });
    var menu = barra.querySelector("select[data-fmt=size]");
    if (menu) menu.addEventListener("change", function () {
      if (menu.value && menu.value !== "azione") avvolgiSelezione(editor, menu.value);
      else if (menu.value === "azione") avvolgiSelezione(editor, "");
      menu.value = "azione";
    });
  }

  window.M5S_FORMATO = {
    formattaMessaggio: formattaMessaggio,
    editorMessaggio: editorMessaggio,
    collegaEditor: collegaEditor,
    leggiEditor: leggiEditor
  };
})();
