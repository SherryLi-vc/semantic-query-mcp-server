// Local-only search. No third-party libraries, requests or query persistence.
const translations = new Map([
  ['运转时有杂音','Noise during operation'], ['异响','Abnormal noise'],
  ['转动有杂音','Noise during rotation'], ['运行异响','Abnormal noise while running'],
  ['拆查发现轴承磨耗','Inspection confirmed bearing wear'],
  ['分析已排除轴承磨损','Analysis ruled out bearing wear'],
  ['客户怀疑轴承磨损','Customer suspects bearing wear'],
  ['轴承磨损导致异响','Bearing wear caused the noise'], ['待拆检','Awaiting inspection'],
  ['美式','Americano'], ['茶','Tea'], ['拿铁','Latte'],
  ['我平时喝美式。','I usually drink an Americano.'], ['这周先喝茶。','Tea for this week.'],
  ['以后都换成拿铁。','Switch to lattes from now on.'], ['同事喜欢美式。','My colleague likes Americanos.'],
  ['建议试试美式。','Try an Americano.']
])
const concepts = [
  ['description','异响',['异响','杂音','噪音','异常噪音','noise','abnormal noise','unusual noise']],
  ['analysis','轴承磨损',['轴承磨损','轴承磨耗','bearing wear','worn bearing','worn bearings']],
  ['analysis','磨损导致异响',['磨损导致异响','轴承磨损导致异响','noise caused by bearing wear','bearing wear caused the noise']]
]
const normalize = s => s.normalize('NFKC').trim().toLowerCase()
function contains(text, term) {
  if (!term) return true
  if (!text) return false
  const values = [text, translations.get(text) || ''].map(normalize)
  return values.some(v => v.includes(term)) ||
    term.split(/\s+/).every(word => values.some(v => v.includes(word)))
}
function searchTickets(description, analysis, literal) {
  const filters = Object.entries({description, analysis}).flatMap(([field, raw]) => {
    const term = normalize(raw)
    if (!term) return []
    const concept = !literal && concepts.find(([column,, words]) =>
      field === column && words.includes(term))
    return [{field, term, key:concept ? concept[1] : null}]
  })
  const hits = []
  for (const ticket of samples.tickets) {
    if (filters.some(f => !f.key && !contains(ticket[f.field], f.term))) continue
    const checks = filters.filter(f => f.key).map(f => ticket.facts[f.key])
    const status = checks.reduce((value,[next]) => samples.combine[value][next], 'MATCH')
    hits.push({ticket, status:checks.length ? status : 'TEXT'})
  }
  return {filters, hits}
}
function atTime(index, value) {
  const key = Object.keys(index).reverse().find(k => Number(k) <= value)
  return index[key]
}
function searchMemory(at, known, who, raw, history) {
  const visible = atTime(atTime(samples.history, at), known)
  const term = normalize(raw)
  return samples.memory.filter(event =>
    visible[event.id] && (who === 'all' || event.subject === who) &&
    (history || ['ACTIVE','REVIEW_REQUIRED'].includes(visible[event.id])) &&
    contains(event.utterance, term)
  ).sort((a,b) => b.occurred-a.occurred).map(event => ({event,status:visible[event.id]}))
}
