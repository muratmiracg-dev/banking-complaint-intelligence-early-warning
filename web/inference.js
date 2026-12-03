/* Portable TF-IDF + multinomial logistic inference. No network or external runtime. */
(function (root) {
  'use strict';
  // Mirror complaint_intelligence/text.py exactly. Python's re module is Unicode-aware:
  // \d is any decimal digit (Nd), \w is any letter/number or "_", \b is a Unicode word
  // boundary and \s is str.isspace(). JavaScript's \d, \w and \b are ASCII-only and its
  // \s differs, so e.g. "١٢٣" or "josé@correo.es" were tokenised differently in the
  // browser and its scores drifted from the Python model by up to 0.02.
  const W = '[\\p{L}\\p{N}_]';
  const SPACES = '\\t\\n\\v\\f\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000';
  const S = `[${SPACES}]`;
  const NS = `[^${SPACES}]`;
  const B = `(?:(?<=${W})(?!${W})|(?<!${W})(?=${W}))`;
  const URL = new RegExp(`https?:\\/\\/${NS}+|www\\.${NS}+`, 'gu');
  const EMAIL = new RegExp(`${B}[\\p{L}\\p{N}_.+-]+@[\\p{L}\\p{N}_.-]+\\.[a-z]{2,}${B}`, 'gu');
  const MASK = new RegExp(`${B}x{2,}${B}`, 'gu');
  const SPACE = new RegExp(`${S}+`, 'gu');
  const TOKEN = new RegExp(`${W}{2,}`, 'gu');
  function clean(text) {
    return String(text || '').toLowerCase().replace(URL, ' ').replace(EMAIL, ' ')
      .replace(MASK, ' ').replace(/\p{Nd}+/gu, ' ').replace(SPACE, ' ')
      .replace(new RegExp(`^${S}+|${S}+$`, 'gu'), '');
  }
  function classify(model, text) {
    const tokens = clean(text).match(TOKEN) || [];
    if (tokens.length < 5) throw new Error('Enter at least five words of an English complaint.');
    const terms = tokens.concat(tokens.slice(0, -1).map((token, i) => token + ' ' + tokens[i + 1]));
    const counts = new Map();
    terms.forEach(t => counts.set(t, (counts.get(t) || 0) + 1));
    const weights = [];
    counts.forEach((n, term) => {
      if (Object.prototype.hasOwnProperty.call(model.vocabulary, term)) {
        const index = model.vocabulary[term];
        weights.push({index, term, weight: (1 + Math.log(n)) * model.idf[index]});
      }
    });
    const norm = Math.sqrt(weights.reduce((sum, x) => sum + x.weight * x.weight, 0));
    if (!norm) throw new Error('No recognized vocabulary. This English model needs human review.');
    weights.forEach(x => x.weight /= norm);
    const result = {};
    Object.entries(model.models).forEach(([target, m]) => {
      const logits = m.coef.map((coef, j) => m.intercept[j] + weights.reduce((sum, x) => sum + coef[x.index] * x.weight, 0));
      const max = Math.max(...logits), exp = logits.map(x => Math.exp(x - max));
      const sum = exp.reduce((a, b) => a + b, 0), probs = exp.map(x => x / sum);
      const winner = probs.indexOf(Math.max(...probs));
      result[target] = {label: m.classes[winner], confidence: probs[winner], review: probs[winner] < m.threshold,
        top_terms: weights.map(x => ({term: x.term, contribution: m.coef[winner][x.index] * x.weight}))
          .filter(x => x.contribution > 0).sort((a, b) => b.contribution - a.contribution).slice(0, 8),
        alternatives: m.classes.map((label, i) => ({label, score: probs[i]})).sort((a, b) => b.score - a.score).slice(0, 3)};
    });
    return result;
  }
  root.ComplaintModel = {clean, classify, tokens: text => clean(text).match(TOKEN) || []};
  if (typeof module !== 'undefined') module.exports = root.ComplaintModel;
})(typeof window !== 'undefined' ? window : globalThis);
