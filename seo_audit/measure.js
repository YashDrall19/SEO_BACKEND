() => {
  const root = document.documentElement;
  const checks = {
    smallText: { count: 0, examples: [] },
    smallTargets: { count: 0, examples: [] },
    wideMedia: { count: 0, examples: [] },
    unnamedControls: { count: 0, examples: [] },
  };
  function record(key, element, evidence) {
    const group = checks[key];
    group.count++;
    const label = (element.getAttribute('aria-label') || element.textContent || element.id || '')
      .trim().replace(/\s+/g, ' ').slice(0, 100);
    const region = element.closest('header,footer,nav,aside,main,[role="banner"],[role="contentinfo"]');
    const example = [region?.getAttribute('role') || region?.localName, element.localName, label, evidence]
      .filter(Boolean).join(' · ');
    if (group.examples.length < 3) group.examples.push(example);
    // Keep frequencies beyond the three examples, bounded for large DOMs.
    if (!label) return;
    group.instances ??= {};
    if (Object.hasOwn(group.instances, example) || Object.keys(group.instances).length < 128) {
      group.instances[example] = (group.instances[example] || 0) + 1;
    }
  }
  function inlineTextLink(el, style) {
    if (!el.matches('a[href]') || el.matches('[role="button"]') || style.display !== 'inline') return false;
    if (el.closest('p')) return true;
    const container = el.parentElement;
    if (container?.matches('span,small,em,strong,cite,abbr') &&
        getComputedStyle(container).display === 'inline' && el.textContent.trim()) return true;
    // A link in running text inherits the surrounding line height. Standalone
    // navigation links, icon buttons and flex items still need size checks.
    let node = el;
    while (node.parentElement) {
      const parent = node.parentElement;
      if (Array.from(parent.childNodes).some(child => child !== node &&
          child.nodeType === Node.TEXT_NODE && child.textContent.trim())) return true;
      if (getComputedStyle(parent).display !== 'inline') break;
      node = parent;
    }
    return false;
  }
  let targetCandidates = 0;
  let controls = 0;
  let textBlocks = 0;
  let media = 0;
  const layoutWidth = root.clientWidth;
  for (const el of document.querySelectorAll('div,section,main,article,small,strong,em,p,li,h1,h2,h3,h4,h5,h6,label,td,span,a[href],button,input,select,textarea,[role="button"],img,video,canvas,svg,table,pre')) {
    const box = el.getBoundingClientRect();
    if (!box.width || !box.height) continue;
    const style = getComputedStyle(el);
    if (style.visibility !== 'visible' || style.opacity === '0') continue;
    const dimensions = Math.round(box.width) + ' × ' + Math.round(box.height) + ' px';
    if (el.matches('img,video,canvas,svg,table,pre')) {
      media++;
      if (box.width > layoutWidth + 1) record('wideMedia', el, dimensions);
      continue;
    }
    if (el.matches('a[href],button,input,select,textarea,[role="button"]')) {
      controls++;
      if (!inlineTextLink(el, style)) {
        targetCandidates++;
        if (box.width < 24 || box.height < 24) record('smallTargets', el, dimensions);
      }
      if (!(el.innerText?.trim() || el.getAttribute('aria-label') || el.getAttribute('aria-labelledby')
        || el.getAttribute('title') || el.labels?.length || el.querySelector('img[alt]:not([alt=""]),svg title')
        || el.matches('input[type=submit],input[type=reset],input[type=button][value]'))) {
        record('unnamedControls', el, dimensions);
      }
    }
    if (Array.from(el.childNodes).some(n => n.nodeType === 3 && n.textContent.trim())) {
      textBlocks++;
      if (parseFloat(style.fontSize) < 12) record('smallText', el, style.fontSize);
    }
  }
  return {
    layoutWidth, contentWidth: root.scrollWidth, height: root.scrollHeight,
    overflow: Math.max(0, root.scrollWidth - layoutWidth),
    controls, targetCandidates, textBlocks, media, checks
  };
}
