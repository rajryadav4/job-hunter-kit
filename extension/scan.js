// Made by `python extension_api.py build` from apply.py: change them there, not here.
self.JH_SCAN = () => {
  // (Workable's icons carry the fallback text "SVGs not supported by this browser.")
  const txt = e => (e && (e.innerText || e.textContent) || '').replace(/SVGs not supported by this browser\.?/gi, '').replace(/\s+/g, ' ').trim();
  // (SmartRecruiters) fields can sit inside web components' open shadow roots: look in those too, in page order
  const deepAll = (sel, root = document, out = []) => { for (const e of root.querySelectorAll('*')) {
      if (e.matches(sel)) out.push(e); if (e.shadowRoot) deepAll(sel, e.shadowRoot, out); } return out; };
  const shadowy = [...document.querySelectorAll('*')].some(e => e.shadowRoot);
  const all = sel => shadowy ? deepAll(sel) : [...document.querySelectorAll(sel)];
  const rootOf = e => e.getRootNode ? e.getRootNode() : document;  // the document, or the shadow root it's in
  const hostOf = e => { const r = rootOf(e); return r && r.host ? r.host : null; };  // the component around it
  const PLACEHOLDER = /^(select|choose|search|pick|type)\b[^a-z]*(one|an option|here)?[.…\s]*$/i;
  const FIELDS_SEL = 'input:not([type=hidden]), select, textarea, [role=combobox], [aria-haspopup=listbox]';
  const seen = e => { const r = e.getBoundingClientRect();
    return !!(r.width || r.height) && (!e.checkVisibility || e.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})); };
  const shownCount = a => [...a.querySelectorAll(FIELDS_SEL)].filter(seen).length;
  const labelFor = el => {
    let t = '';
    const lb = el.getAttribute('aria-labelledby');  // wins over aria-label (Rippling's aria-label is "Select...")
    if (lb) t = txt(rootOf(el).getElementById(lb.split(/\s+/)[0]));  // the label, not the description after it
    if (!t && el.id) { const l = rootOf(el).querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) t = txt(l); }
    if (!t) t = el.getAttribute('aria-label') || '';
    if (!t) { const l = el.closest('label'); if (l) t = txt(l); }
    // (Duolingo) the <label for> names the group around a dropdown's button, not the button itself
    for (let a = el.parentElement, d = 0; !t && a && d < 6 && !a.matches('form, fieldset'); d++, a = a.parentElement) {
      if (shownCount(a) > 1) break;  // past this field's own block
      if (a.id) { const l = rootOf(a).querySelector(`label[for="${CSS.escape(a.id)}"]`); if (l && !l.contains(el)) t = txt(l); }
      // (Duolingo) or the hidden input in the block that holds the picked value ("School": a search-and-pick box)
      if (!t) { const l = [...a.querySelectorAll('label[for]')].find(x => { const v = rootOf(x).getElementById(x.htmlFor);
        return v && v.type === 'hidden' && a.contains(v); }); if (l) t = txt(l); }
    }
    if (!t && hostOf(el)) t = hostOf(el).getAttribute('label') || hostOf(el).getAttribute('aria-label') || '';  // the component's own label
    return PLACEHOLDER.test(t) ? '' : t;
  };
  // a parent of the field (the same block) says it's required: aria-required="true" on the group around a dropdown
  const groupRequired = el => { for (let a = el.parentElement, d = 0; a && d < 6 && !a.matches('form, fieldset'); d++, a = a.parentElement) {
      if (shownCount(a) > 1) return false;
      if (a.getAttribute('aria-required') === 'true' || a.querySelector('input[type=hidden][required]')) return true;
    } return false; };
  // a label that names one choice ("Yes", "Python"), not the question
  const isOption = l => { if (l.tagName !== 'LABEL') return false;
    const t = l.htmlFor ? rootOf(l).getElementById(l.htmlFor) : l.querySelector('input');
    return !!t && /^(radio|checkbox)$/i.test(t.type || ''); };
  const question = el => {
    const fs = el.closest('fieldset');
    if (fs) {  // <legend>, or (Ashby) the fieldset's own <label> above its choices
      const q = [...fs.querySelectorAll('legend, label')].find(x => x.closest('fieldset') === fs && !isOption(x) && txt(x));
      if (q) return txt(q);
    }
    const grp = el.closest('[role=radiogroup],[role=group]');
    if (grp) { const t = grp.getAttribute('aria-label') || (grp.getAttribute('aria-labelledby') ? txt(rootOf(grp).getElementById(grp.getAttribute('aria-labelledby'))) : ''); if (t) return t; }
    const choice = /^(radio|checkbox)$/i.test(el.type || '');
    let c = el.parentElement;
    for (let d = 0; c && d < 6; d++, c = c.parentElement) {
      // a choice's question sits in its own block: past text boxes and dropdowns it's another field's label
      if (choice && c.querySelector('input:not([type=radio]):not([type=checkbox]):not([type=hidden]), select, textarea')) return '';
      // the nearest heading or label BEFORE the field (Breezy puts an unlinked <h3> above each box), never one that
      // labels another field
      let best = null;
      for (const cand of c.querySelectorAll('legend, label, h3, h4, .application-label, [class*="label"], [class*="question"]')) {
        if (isOption(cand) || cand.querySelector('input,select,textarea') || !txt(cand) || cand.contains(el)) continue;
        if (cand.tagName === 'LABEL' && cand.htmlFor && cand.htmlFor !== el.id && rootOf(cand).getElementById(cand.htmlFor)) continue;
        if (cand.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) best = cand;
      }
      if (best) return txt(best);
    }
    return '';
  };
  // What a field shows: a <select>'s chosen option, or the value picked in a search-and-pick dropdown.
  const shownOf = el => {
    if (el.tagName === 'SELECT') { const o = el.selectedOptions[0]; return o && o.value !== '' ? txt(o) : ''; }
    if (el.getAttribute('role') !== 'combobox' && !el.getAttribute('aria-autocomplete')) return '';
    const box = el.closest('[class*="select__control"], [class*="-control"]');
    const v = box && box.querySelector('[class*="single-value"], [class*="singleValue"], [class*="multi-value"]');
    return v ? txt(v) : '';
  };
  // react-select's invisible "required" stand-in (Greenhouse): there only while its dropdown is still empty
  const isProxy = el => el.tagName === 'INPUT' && el.getAttribute('aria-hidden') === 'true' && el.tabIndex === -1
    && !/^(radio|checkbox|file)$/i.test(el.type || '');
  const proxyOf = el => { let c = el.parentElement;
    for (let d = 0; c && d < 5; d++, c = c.parentElement) {
      const px = c.querySelector('input[aria-hidden="true"][tabindex="-1"][required]');
      if (px) return px;
      if (c.querySelectorAll('[role=combobox]').length > 1) return null;
    }
    return null; };
  // Tags stay put: a field tagged by an earlier scan keeps its data-jh, only new ones get the next number. (Renumbering
  // on every scan let a scan made while a dropdown list was open shift every tag after it.)
  const out = [];
  let i = 1 + Math.max(-1, ...all('[data-jh]').map(e => parseInt(e.getAttribute('data-jh').slice(2), 10) || 0));
  const used = new Set();
  const tag = el => { let id = el.getAttribute('data-jh');
    if (!id || used.has(id)) { id = 'jh' + (i++); el.setAttribute('data-jh', id); }  // a copied node gets its own
    used.add(id); return id; };
  // a honeypot: a box people never see, there to catch bots ("hp_7f2b", "Please leave this field blank")
  const isTrap = el => { const r = el.getBoundingClientRect(), st = getComputedStyle(el);
    const tag = `${el.name || ''} ${el.id || ''} ${el.getAttribute('autocomplete') || ''}`;
    return !/^(radio|checkbox|file|hidden)$/i.test(el.type || '') && (/(^|[_-])(hp|honeypot|bot[_-]?field)([_-]|$)|honeypot/i.test(tag)
      || /leave (this )?(field )?(blank|empty)|do not (fill|complete)|don'?t fill/i.test(`${labelFor(el)} ${el.placeholder || ''}`)
      // off the page (a honeypot parked at -9999px), not just scrolled out of view: a field above the screen is real
      || st.opacity === '0' || r.right + scrollX < 0 || r.bottom + scrollY < 0 || r.left + scrollX < -500); };
  // a search box that picks from its own list (Duolingo's School / Degree): a dropdown, not the site's search bar
  const searchPick = el => { for (let a = el.parentElement, d = 0; a && d < 4; d++, a = a.parentElement) {
      if (a.querySelector('[role=listbox]')) return true; if (shownCount(a) > 1) return false; } return false; };
  for (const el of all('input, select, textarea')) {
    if (isProxy(el) || isTrap(el)) continue;
    const type = (el.getAttribute('type') || el.tagName).toLowerCase();
    const pickBox = type === 'search' && searchPick(el);
    if (['hidden', 'submit', 'button', 'image', 'reset', 'search'].includes(type) && !pickBox) continue;
    if (pickBox && !seen(el)) continue;  // its invisible twin
    const r = el.getBoundingClientRect();
    if (!(r.width || r.height) && !['file', 'radio', 'checkbox'].includes(type)) continue;
    const id = tag(el);
    let own = labelFor(el);
    if (type === 'file' && /^(attach|upload|browse|choose|select)\b/i.test(own || ''))  // "Choose a file or drop it here"
      own = question(el) || (hostOf(el) && (hostOf(el).getAttribute('label') || hostOf(el).getAttribute('data-test') || '').replace(/[_-]+/g, ' '))
        || (el.id || el.name || '').replace(/[_-]+/g, ' ');
    const isChoice = type === 'radio' || type === 'checkbox';
    out.push({
      id, type, name: el.name || '', role: el.getAttribute('role') || (pickBox ? 'combobox' : ''),
      label: isChoice ? (question(el) || (type === 'checkbox' && own) || el.name) : (own || question(el) || el.placeholder || el.name),
      option: isChoice ? own : '',
      value: el.value || '', checked: !!el.checked, placeholder: el.placeholder || '',
      required: !!(el.required || el.getAttribute('aria-required') === 'true' || groupRequired(el) || /[*✱]\s*$/.test(own || question(el))
                   || (hostOf(el) && hostOf(el).hasAttribute('required'))
                   || (el.getAttribute('role') === 'combobox' && proxyOf(el))),
      options: el.tagName === 'SELECT' ? [...el.options].map(o => o.text.trim()) : [],
      shown: shownOf(el),
      accept: el.getAttribute('accept') || '',
      hint: el.getAttribute('data-ui') || el.getAttribute('data-qa') || (hostOf(el) && hostOf(el).getAttribute('data-test')) || '',
    });
  }
  // Custom dropdowns that aren't inputs (Rippling, Workday-style): <div role=combobox>, <button aria-haspopup=listbox>
  for (const el of all('[role=combobox]:not(input):not(select), [aria-haspopup=listbox]:not(input):not(select)')) {
    if (el.querySelector('input, select')) continue;  // a search box inside: handled as that input
    const r = el.getBoundingClientRect();
    if (!(r.width || r.height)) continue;
    const id = tag(el);
    const shown = txt(el);
    out.push({id, type: 'listbox', name: el.getAttribute('name') || '', role: 'listbox', label: labelFor(el) || question(el),
              option: '', value: PLACEHOLDER.test(shown) ? '' : shown, checked: false, placeholder: '', options: [], shown: '',
              required: el.getAttribute('aria-required') === 'true' || groupRequired(el) || /[*✱]\s*$/.test(labelFor(el) || question(el)),
              accept: '', hint: ''});
  }
  // Button-style choices (Ashby Yes/No, pill selectors): short buttons sharing a question
  const SKIP = /^(upload|attach|remove|delete|submit|apply|next|back|cancel|enter manually|locate me|add|browse|dropbox|google drive|onedrive)/i;
  for (const el of all('button:not([type=submit]), [role=radio]')) {
    if (el.closest('form') === null && !el.closest('[class*="field"],[class*="question"]')) continue;
    const t = txt(el); const r = el.getBoundingClientRect();
    if (!t || t.length > 40 || SKIP.test(t) || !(r.width || r.height)) continue;
    const id = tag(el);
    out.push({id, type: 'button', name: '', role: el.getAttribute('role') || 'button', label: question(el),
              option: t, value: '', checked: el.getAttribute('aria-checked') === 'true' || el.getAttribute('aria-pressed') === 'true',
              required: /[*✱]\s*$/.test(question(el)), options: []});
  }
  return out;
};

self.JH_CODE_PICKER = e => {
  let c = e.parentElement;
  for (let d = 0; c && d < 4; d++, c = c.parentElement) {
    // stop once the group holds other fields too: that's the form, not the phone widget
    const others = [...c.querySelectorAll('input:not([type=hidden]), textarea')].filter(x => x !== e && !x.closest('[role=combobox]') && x.getAttribute('role') !== 'combobox');
    if (others.length > 0) break;
    for (const x of c.querySelectorAll('select, [role=combobox], button, [class*=country], [class*=flag], [class*=iti], [class*=dial]')) {
      if (x === e || x.contains(e)) continue;
      const t = (x.innerText || x.value || '') + ' ' + (x.className || '') + ' ' + (x.getAttribute('aria-label') || '');
      if (/\+\s?\d{1,3}\b|country|flag|\biti\b|dial/i.test(t)) return true;
    }
  }
  return false;
};
