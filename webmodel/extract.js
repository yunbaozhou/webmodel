// Injected into every frame. Collects interactive elements, tags them with
// data-wm-id so Python can verify that each candidate locator resolves to
// exactly this element. Returns a JSON-serialisable list.
(prefix) => {
  const INTERACTIVE_ROLES = new Set([
    'button', 'link', 'textbox', 'searchbox', 'combobox', 'listbox', 'option',
    'checkbox', 'radio', 'switch', 'slider', 'spinbutton', 'tab', 'menuitem',
    'menuitemcheckbox', 'menuitemradio', 'treeitem', 'gridcell'
  ]);

  // Cut off by an ancestor that hides what overflows it: the slides of a carousel or tab pager that are not the
  // current one. An ancestor that scrolls does not hide anything (its content can be scrolled into its box), so
  // from there upwards the element counts as being anywhere inside that box.
  // Positioned elements are only clipped by their containing block and what is above it; fixed ones by nothing.
  const clippedAway = (el, r) => {
    let x1 = r.left, x2 = r.right, y1 = r.top, y2 = r.bottom;
    let pos = getComputedStyle(el).position;
    for (let a = el.parentElement; a && a !== document.body && a !== document.documentElement; a = a.parentElement) {
      const s = getComputedStyle(a);
      const contains = s.position !== 'static' || s.transform !== 'none';
      if (pos === 'fixed') { if (s.transform === 'none') continue; }
      else if (pos === 'absolute' && !contains) continue;
      pos = s.position === 'static' ? 'static' : s.position;
      if (s.overflowX === 'visible' && s.overflowY === 'visible') continue;
      const b = a.getBoundingClientRect();
      const scrollsX = /auto|scroll/.test(s.overflowX) && a.scrollWidth > a.clientWidth + 1;
      const scrollsY = /auto|scroll/.test(s.overflowY) && a.scrollHeight > a.clientHeight + 1;
      if (scrollsX) { x1 = b.left; x2 = b.right; }
      else if (s.overflowX !== 'visible' && (x2 <= b.left + 1 || x1 >= b.right - 1)) return true;
      if (scrollsY) { y1 = b.top; y2 = b.bottom; }
      else if (s.overflowY !== 'visible' && (y2 <= b.top + 1 || y1 >= b.bottom - 1)) return true;
    }
    return false;
  };

  const isVisible = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return false;
    const s = getComputedStyle(el);
    if (s.visibility === 'hidden' || s.display === 'none' || parseFloat(s.opacity) === 0) return false;
    if (clippedAway(el, r)) return false;
    return true;
  };

  // Frameworks that draw the placeholder as an element next to the <input> (uni-app, Taro) hide it once the field
  // has a value; its text is still the field's name.
  const drawnPlaceholder = (el) => {
    const p = el.parentElement && el.parentElement.querySelector('[class*=placeholder]');
    return p && !p.contains(el) ? text(p.textContent).slice(0, 40) : '';
  };

  // Elements a front-end framework gave a click handler (recorded by the hook installed before the page's scripts).
  const listens = (el) => typeof window.__wmHasClick === 'function' && window.__wmHasClick(el);
  // Custom elements of mobile web frameworks that are buttons and links by definition.
  const FRAMEWORK_ROLES = {'uni-button': 'button', 'uni-navigator': 'link', 'taro-button-core': 'button', 'taro-navigator-core': 'link'};

  const text = (s) => (s || '').replace(/\s+/g, ' ').trim();

  const implicitRole = (el) => {
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    if (tag === 'a' && el.hasAttribute('href')) return 'link';
    if (tag === 'button' || tag === 'summary') return 'button';
    if (FRAMEWORK_ROLES[tag]) return FRAMEWORK_ROLES[tag];
    if (tag === 'select') return (el.multiple || el.size > 1) ? 'listbox' : 'combobox';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'input') {
      if (['button', 'submit', 'reset', 'image'].includes(type)) return 'button';
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'range') return 'slider';
      if (type === 'number') return 'spinbutton';
      if (type === 'search') return 'searchbox';
      if (type === 'file') return 'button';
      if (el.hasAttribute('list')) return 'combobox';
      return 'textbox';
    }
    if (el.isContentEditable) return 'textbox';
    return null;
  };

  const labelText = (el) => {
    const parts = [];
    if (el.labels && el.labels.length) {
      for (const l of el.labels) {
        // label text without the text of nested controls
        const clone = l.cloneNode(true);
        clone.querySelectorAll('input,select,textarea,button').forEach(n => n.remove());
        parts.push(text(clone.textContent));
      }
    }
    return text(parts.join(' '));
  };

  const accName = (el) => {
    const al = el.getAttribute('aria-label');
    if (al && text(al)) return text(al);
    const lb = el.getAttribute('aria-labelledby');
    if (lb) {
      const t = lb.split(/\s+/).map(id => {
        const n = el.getRootNode().getElementById ? el.getRootNode().getElementById(id) : document.getElementById(id);
        return n ? text(n.textContent) : '';
      }).join(' ');
      if (text(t)) return text(t);
    }
    const lab = labelText(el);
    if (lab) return lab;
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    if (tag === 'input' && ['button', 'submit', 'reset'].includes(type)) return text(el.value || type);
    if (tag === 'input' && type === 'image') return text(el.alt || 'Submit');
    if (['input', 'textarea'].includes(tag)) {
      if (el.placeholder) return text(el.placeholder);
      if (el.title) return text(el.title);
      return '';
    }
    if (tag === 'select') return text(el.title || '');
    let t = text(el.innerText || el.textContent);
    if (!t) {
      const img = el.querySelector('img[alt]');
      if (img) t = text(img.alt);
    }
    if (!t && el.title) t = text(el.title);
    return t.slice(0, 120);
  };

  // Controls without a proper label are common in real forms: "<h3>Dropdown List</h3><select>", a table cell or a
  // sibling <label> without "for". Take the short text right before the control as its name.
  const nearbyText = (el) => {
    const ok = (s) => { s = text(s); return s && s.length <= 40 ? s.replace(/[:：*]\s*$/, '') : ''; };
    let p = el.previousElementSibling;
    if (p && /^(LABEL|SPAN|B|STRONG|H1|H2|H3|H4|H5|H6|P|DIV|TD|TH|DT)$/.test(p.tagName) && !p.querySelector('input,select,textarea,button')) {
      const t = ok(p.innerText); if (t) return t;
    }
    const prevText = el.previousSibling && el.previousSibling.nodeType === 3 ? ok(el.previousSibling.textContent) : '';
    if (prevText) return prevText;
    // component libraries (Element, Ant Design, Layui, Vant, Arco, Naive, TDesign): the label lives in the form item
    const item = el.closest('.el-form-item,.ant-form-item,.form-group,.form-item,.layui-form-item,.van-field,.arco-form-item,.n-form-item,.t-form__item');
    if (item && item.querySelectorAll('input:not([type=hidden]),select,textarea').length <= 2) {
      const lab = item.querySelector('.el-form-item__label,.ant-form-item-label,.layui-form-label,.van-field__label,.arco-form-item-label,.n-form-item-label,.t-form__label,label');
      if (lab && !lab.contains(el)) { const t = ok(lab.innerText); if (t) return t; }
    }
    // a select box that only shows placeholder text ("请选择")
    const sel = el.closest('.el-select,.ant-select,.arco-select,.n-select,.t-select,.el-date-editor,.ant-picker');
    if (sel) {
      const ph = sel.querySelector('[class*=placeholder]');
      if (ph) { const t = ok(ph.innerText); if (t) return t; }
    }
    for (let up = el.parentElement, i = 0; up && i < 2; up = up.parentElement, i++) {
      if (up.querySelectorAll('input,select,textarea').length > 1) break;   // a container of several fields names none
      p = up.previousElementSibling;
      if (p && /^(LABEL|SPAN|B|STRONG|H1|H2|H3|H4|H5|H6|P|DIV|TD|TH|DT)$/.test(p.tagName) && !p.querySelector('input,select,textarea,button')) {
        const t = ok(p.innerText); if (t) return t;
      }
    }
    return '';
  };

  const cssPath = (el) => {
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1 && parts.length < 8) {
      let part = cur.tagName.toLowerCase();
      if (cur.id && /^[A-Za-z][\w-]*$/.test(cur.id) && !/\d{3,}/.test(cur.id)) {
        parts.unshift('#' + cur.id);
        break;
      }
      const parent = cur.parentElement;
      if (parent) {
        const same = [...parent.children].filter(c => c.tagName === cur.tagName);
        if (same.length > 1) part += `:nth-of-type(${same.indexOf(cur) + 1})`;
      }
      parts.unshift(part);
      cur = parent;
    }
    return parts.join(' > ');
  };

  // Walk the DOM including open shadow roots.
  const all = [];
  const walk = (root) => {
    for (const el of root.querySelectorAll('*')) {
      all.push(el);
      if (el.shadowRoot) walk(el.shadowRoot);
    }
  };
  walk(document);

  const seen = new Set();
  const out = [];
  let i = 0;
  for (const el of all) {
    const tag = el.tagName.toLowerCase();
    if (['script', 'style', 'noscript', 'template', 'svg', 'path', 'option', 'html', 'body'].includes(tag)) continue;
    if (tag === 'input' && (el.type || '').toLowerCase() === 'hidden') continue;
    const explicit = el.getAttribute('role');
    let role = explicit && INTERACTIVE_ROLES.has(explicit) ? explicit : implicitRole(el);
    let custom = false;
    // a <label> is the name of its control, not a control of its own (themes give labels a pointer cursor)
    // Exception: a label whose own control is hidden is the visible half of a custom checkbox/switch - keep it.
    if (!role && tag === 'label') {
      const ctl = el.control || el.querySelector('input,select,textarea');
      if (!ctl || isVisible(ctl)) continue;
    }
    if (!role) {
      // Custom widgets: onclick / tabindex / pointer cursor that the parent does not already have.
      const s = getComputedStyle(el);
      const pointer = s.cursor === 'pointer' && (!el.parentElement || getComputedStyle(el.parentElement).cursor !== 'pointer');
      const tabbable = el.hasAttribute('tabindex') && el.tabIndex >= 0;
      if (el.hasAttribute('onclick') || tabbable || pointer) {
        if (!text(el.innerText) && !el.querySelector('img,svg')) continue;
        role = 'generic-clickable';
        custom = true;
      } else if (listens(el)) {
        // Only a click handler says this is a control. Accept it with a short label, or as a small icon.
        // A wrapper whose text is nothing but the labels of the handlers inside it is not a control of its own.
        const label = text(el.innerText);
        if (label.length > 80) continue;
        if (!label && !el.querySelector('img,svg')) {
          const b = el.getBoundingClientRect();
          if (b.width > 64 || b.height > 64) continue;        // an unlabeled area, not an icon button
        }
        const inner = [...el.querySelectorAll('*')].filter(listens);
        if (inner.length) {
          let own = label;
          for (const d of inner) own = own.replace(text(d.innerText), '');
          if (text(own).length < 2) continue;
        }
        role = 'generic-clickable';
        custom = true;
      }
    }
    if (!role) continue;
    // Skip clickable containers whose clickable descendants were/will be captured.
    if (custom && el.querySelector('a[href],button,input,select,textarea,[role=button],[role=link]')) continue;
    if (!isVisible(el)) continue;
    if (seen.has(el)) continue;
    seen.add(el);

    const id = `${prefix}${++i}`;
    el.setAttribute('data-wm-id', id);
    const r = el.getBoundingClientRect();
    // container context for repeated controls (table rows, list items, cards)
    const cont = el.closest('tr,li,[role=row],[role=listitem],article');
    let ctx = null, rowKey = null, contRole = null;
    if (cont) {
      ctx = text(cont.innerText).slice(0, 80);
      const tag2 = cont.tagName.toLowerCase();
      contRole = cont.getAttribute('role') || (tag2 === 'tr' ? 'row' : tag2 === 'li' ? 'listitem' : null);
      const firstCell = tag2 === 'tr' ? cont.querySelector('td,th') : null;
      rowKey = text(firstCell ? firstCell.innerText : '').slice(0, 40) || ctx.split(' ')[0];
    }
    // risk context: the label of the button that submits this element's form (Enter in a field == that button),
    // and the text of the dialog the element sits in (a bare "确定" is only as dangerous as its dialog)
    const form = el.closest('form');
    let formSubmit = null;
    if (form) {
      const sb = form.querySelector('button[type=submit],input[type=submit],input[type=image],button:not([type])');
      if (sb) formSubmit = accName(sb).slice(0, 60) || null;
    }
    const dlg = el.closest('[role=dialog],[role=alertdialog],[aria-modal=true],dialog,.modal,.el-dialog,.el-message-box,' +
      '.el-popconfirm,.el-popover,.ant-modal,.ant-popconfirm,.ant-popover,.MuiDialog-root,.layui-layer,.van-dialog');
    const uniq = (sel) => { try { const n = document.querySelectorAll(sel); return n.length === 1 && n[0] === el; } catch (e) { return false; } };
    const cssP = cssPath(el), nameAttr = el.getAttribute('name');
    const fast = {
      css: uniq(cssP),
      id: !!el.id && uniq('#' + CSS.escape(el.id)),
      name: !!nameAttr && uniq(tag + '[name="' + nameAttr.replace(/"/g, '\\"') + '"]'),
    };
    let name = accName(el), nameFrom = null;
    if (!name && ['input', 'select', 'textarea'].includes(tag)) { name = nearbyText(el) || drawnPlaceholder(el); if (name) nameFrom = 'nearby'; }
    if (!name && custom) {
      // an icon-only control (a hand-drawn checkbox or radio circle): the words beside it say what it is
      const side = (n) => (n && !n.querySelector('input,select,textarea,button') ? text(n.innerText) : '');
      const t = side(el.nextElementSibling) || side(el.previousElementSibling) || (el.parentElement ? side(el.parentElement) : '');
      if (t) { name = t.slice(0, 60); nameFrom = 'nearby'; }
      else {
        // an icon inside a field's row (clear, show password, scan): say what the icon is, if its class tells, and which field
        const cls = (el.getAttribute('class') || '') + ' ' + [...el.querySelectorAll('[class]')].slice(0, 4).map(c => c.getAttribute('class')).join(' ');
        const kind = (cls.match(/clear|close|delete|eye|search|scan|plus|minus|add|more|back|arrow|refresh|edit|copy/i) || ['icon'])[0].toLowerCase();
        let field = null;
        for (let up = el.parentElement, k = 0; up && k < 3 && !field; up = up.parentElement, k++) {
          const f = up.querySelectorAll('input:not([type=hidden]),textarea');
          if (f.length === 1) field = f[0]; else if (f.length > 1) break;
        }
        if (!field) {  // not grouped in the DOM: the visible field on the same line, closest to the icon
          const b = el.getBoundingClientRect(), cy = b.top + b.height / 2;
          let best = 1e9;
          for (const f of document.querySelectorAll('input:not([type=hidden]),textarea')) {
            const fr = f.getBoundingClientRect();
            if (cy < fr.top - 4 || cy > fr.bottom + 4 || !isVisible(f)) continue;
            const d = Math.max(0, fr.left - b.right, b.left - fr.right);
            if (d < best) { best = d; field = f; }
          }
        }
        const of = field ? accName(field) || nearbyText(field) || drawnPlaceholder(field) : '';
        if (of || kind !== 'icon') { name = of ? `${kind} (${of.slice(0, 40)})` : kind; nameFrom = 'nearby'; }
      }
    }
    const info = {
      wm_id: id,
      fast,
      name_from: nameFrom,
      form_submit: formSubmit,
      dialog: dlg ? text(dlg.innerText).slice(0, 160) || null : null,
      tag,
      role,
      custom,
      name,
      type: (el.getAttribute('type') || '').toLowerCase() || null,
      label: labelText(el) || null,
      placeholder: el.getAttribute('placeholder'),
      html_id: el.id || null,
      html_name: el.getAttribute('name'),
      testid: el.getAttribute('data-testid') || el.getAttribute('data-test') || el.getAttribute('data-qa'),
      href: tag === 'a' ? el.getAttribute('href') : null,
      text: text(el.innerText || '').slice(0, 120) || null,
      required: el.required || el.getAttribute('aria-required') === 'true' || false,
      disabled: el.disabled || el.getAttribute('aria-disabled') === 'true' || false,
      expanded: el.getAttribute('aria-expanded'),
      haspopup: el.getAttribute('aria-haspopup'),
      in_form: !!el.closest('form'),
      in_shadow: el.getRootNode() !== document,
      css: cssP,
      box: [Math.round(r.x + window.scrollX), Math.round(r.y + window.scrollY), Math.round(r.width), Math.round(r.height)],
      context: ctx, row_key: rowKey, container_role: contRole,
    };
    if (tag === 'select') {
      info.options = [...el.options].map(o => ({ value: o.value, label: text(o.textContent) }));
      info.value = el.value;
    } else if (role === 'checkbox' || role === 'radio' || role === 'switch') {
      info.checked = el.checked ?? (el.getAttribute('aria-checked') === 'true');
      if (tag === 'input') info.value = el.value;
    } else if (tag === 'input' || tag === 'textarea') {
      info.value = el.type === 'password' ? null : (el.value || null);
    }
    out.push(info);
  }
  // Output regions: where results show up (live regions, alerts, tables, <output>).
  for (const el of all) {
    if (seen.has(el)) continue;
    if (!el.matches('[aria-live],[role=alert],[role=status],[role=log],output,table')) continue;
    if (el.tagName.toLowerCase() === 'table' && !isVisible(el)) continue;
    seen.add(el);
    const id = `${prefix}${++i}`;
    el.setAttribute('data-wm-id', id);
    const cap = el.tagName.toLowerCase() === 'table' && el.querySelector('caption');
    out.push({
      wm_id: id, tag: el.tagName.toLowerCase(), role: 'output', custom: false,
      name: text(el.getAttribute('aria-label') || (cap && cap.textContent) || el.id || el.getAttribute('role') || 'output'),
      html_id: el.id || null, text: text(el.innerText || '').slice(0, 120) || null,
      css: cssPath(el), box: (() => { const r = el.getBoundingClientRect(); return [Math.round(r.x + window.scrollX), Math.round(r.y + window.scrollY), Math.round(r.width), Math.round(r.height)]; })(),
    });
  }
  return { url: location.href, title: document.title, elements: out };
}
