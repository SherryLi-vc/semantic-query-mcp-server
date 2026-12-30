const $ = id => document.getElementById(id)
const online = /^https?:$/.test(location.protocol)
const params = new URLSearchParams(location.search)
let memory = params.get('scene') === 'memory'
let english = params.get('lang') === 'en' ||
  (!params.has('lang') && online && !navigator.language.startsWith('zh'))
const tr = (zh,en) => english ? en : zh
const display = text => english ? translations.get(text) || text : text
const labels = {
 MATCH:['符合','Match'], CONFLICT:['已排除','Ruled out'], UNKNOWN:['不确定','Uncertain'],
 TEXT:['原文命中','Text hit'], ACTIVE:['仍适用','Active'], EXPIRED:['已到期','Expired'],
 SUPERSEDED:['已替换','Replaced'], REVIEW_REQUIRED:['需核对','Review'],
 self:['我','Me'], peer:['同事','Colleague'], assistant:['助手','Assistant']
}
const caption = key => tr(...labels[key])
const presets = {
 wear:[['异响','noise'],['轴承磨损','bearing wear']],
 cause:[['',''],['磨损导致异响','noise caused by bearing wear']],
 pending:[['',''],['待拆检','awaiting inspection']]
}
function preset(name) {
 const [a,b] = presets[name]
 $('description').value = tr(...a)
 $('analysis').value = tr(...b)
 $('literal').checked = false
 update()
}
function times(at,known=at) {
 $('at').value = at
 $('known').value = known
 $('sync').checked = at === known
 $('history').checked = true
 $('search').value = ''
 $('who').value = 'self'
 update()
}
function setScene(value) {
 memory = value
 if (online) {
  const url = new URL(location.href)
  url.searchParams.set('lang',tr('zh','en'))
  url.searchParams.set('scene',memory?'memory':'service')
  history.replaceState(null,'',url)
 }
 render()
}
function render() {
 document.documentElement.lang = tr('zh-CN','en')
 $('lang').lang = tr('en','zh')
 $('lang').hidden = false
 $('service').setAttribute('aria-pressed',!memory)
 $('memory').setAttribute('aria-pressed',memory)
 $('tickets').hidden = memory
 $('memories').hidden = !memory
 const copy = {
  lang:['English','中文'],service:['查工单','Service tickets'],memory:['记忆回溯','Memory'],
  intro:memory ? ['拖动时间，看看一周的临时选择和长期偏好有什么不同。','Move through time to see when a temporary choice expires.']
    : ['在 8 张工单里，分别查故障描述和检修分析。留空的一栏不限。','Search the problem and inspection notes across eight tickets. Leave either field blank to skip it.'],
  symptom:['故障描述','Reported problem'],diagnosis:['检修分析','Inspection notes'],
  literalText:['只找字词，不判断意思','Search text only, without judging the evidence'],
  wear:['轴承磨损','Bearing wear'],cause:['磨损导致异响','Wear caused noise'],pending:['待拆检','Awaiting inspection'],
  words:['原话里包含','Words in the record'],person:['说的是谁','Subject'],
  eventLabel:['回到哪个时间','Event time'],knownLabel:['记录截止时间','Recorded by'],
  together:['同步调节时间','Move times together'],past:['也看过期和被替换的记录','Include expired and replaced records'],
  tea:['25 · 临时喝茶','25 · Tea'],coffee:['35 · 恢复美式','35 · Americano'],latte:['45 · 改喝拿铁','45 · Latte'],
  delay:['45 · 只看到 40','45 · Known by 40'],
  reset:['恢复示例','Reset'],source:memory?['查看记忆原文','View memory records']:['查看工单原文','View ticket records'],
  note:['只在浏览器里查样例。输入不会上传，也不调用 AI。','Search runs on sample data in this browser. No query uploads or AI calls.']
 }
 for (const [key,values] of Object.entries(copy)) $(key).textContent=tr(...values)
 document.querySelector('h1').textContent=memory?tr('那时候，我喝什么？','What did I drink back then?'):tr('轴承真的磨损了吗？','Which tickets confirm bearing wear?')
 document.title=document.querySelector('h1').textContent+' · Semantic Query MCP'
 document.querySelectorAll('.primary').forEach(b=>b.textContent=tr('查询','Search'))
 document.querySelectorAll('.try').forEach(el=>el.textContent=tr('试试看','Try'))
 $('description').placeholder=tr('例如：杂音','e.g. noise')
 $('analysis').placeholder=tr('例如：排除','e.g. ruled out')
 $('search').placeholder=tr('试试美式、茶、拿铁','Try Americano, tea or latte')
 for(const o of $('who').options) o.textContent=o.value==='all'?tr('所有人','Everyone'):caption(o.value)
 for(const o of $('status').options) o.textContent=o.value==='all'?tr('全部判断','All verdicts'):caption(o.value)
 $('status').setAttribute('aria-label',tr('按判断筛选','Filter by verdict'))
 const file=(memory?'memory':'service')+'.jsonl'
 $('source').href=(online?'https://github.com/SherryLi-vc/semantic-query-mcp-server/blob/main/':'../')+'examples/fields/data/'+file
 update(false)
}
function element(tag,text,style) {
 const el=document.createElement(tag)
 el.textContent=text
 if(style) el.className=style
 return el
}
function addRow(id,subtitle,quote,status,reason,original,needle) {
 const row=element('details','')
 const title=element('summary','')
 const text=element('q',quote)
 const index=needle?quote.toLowerCase().indexOf(needle.toLowerCase()):-1
 if(index>=0) text.replaceChildren(quote.slice(0,index),element('mark',quote.slice(index,index+needle.length)),quote.slice(index+needle.length))
 const style=status==='CONFLICT'?'negative':['UNKNOWN','EXPIRED','SUPERSEDED'].includes(status)?'unknown':''
 title.append(element('small',id.toUpperCase()),element('span',subtitle),text,element('b',caption(status),style))
 const why=element('div','','explain')
 why.append(element('p',reason),element('small',original))
 row.append(title,why)
 $('results').append(row)
}
function tickets() {
 const {filters,hits}=searchTickets($('description').value,$('analysis').value,$('literal').checked)
 const judged=filters.some(f=>f.key)
 $('status').hidden=!judged
 const shown=hits.filter(h=>!judged || $('status').value==='all' || $('status').value===h.status)
 const count=key=>hits.filter(h=>h.status===key).length
 $('count').textContent=judged ? tr('符合 '+count('MATCH')+' · 排除 '+count('CONFLICT')+' · 不确定 '+count('UNKNOWN'),
   count('MATCH')+' matches · '+count('CONFLICT')+' ruled out · '+count('UNKNOWN')+' uncertain')
   : tr('找到 '+hits.length+' 张工单',hits.length+' tickets found')
 const modes=filters.map(f=> (f.field==='description'?tr('描述','Problem'):tr('分析','Analysis'))+
   (f.key?tr('按含义',' by meaning'):tr('按文字',' by text')))
 $('hint').textContent=(modes.join(' · ') || tr('未限定条件','All tickets'))+tr('。点开工单看依据。',' · Open a ticket to see why.')
 for(const {ticket:r,status} of shown) {
  const state=r.facts['轴承磨损'][1]
  let reason
  if(!judged) reason=filters.length?tr('原文或译文里有这些字，不代表已经证实。','These words appear in the record or its translation. A text hit does not prove the claim.'):tr('未设置条件，显示全部工单。','No filter applied.')
  else if(status==='CONFLICT') reason=tr('检修人员明确排除了轴承磨损。','The inspection explicitly ruled out bearing wear.')
  else if(status==='UNKNOWN') {
   if(filters.some(f=>f.key==='磨损导致异响')) reason=tr('分析里没有明确说明磨损引起了异响。','The notes do not establish that wear caused the noise.')
   else if(state==='suspected') reason=tr('客户只是怀疑，还没有检查结果。','The customer suspects wear. There is no confirmation.')
   else if(state==='unknown'||!r.analysis) reason=tr('还没有检查结果，不能确认磨损。','No inspection result is available to confirm wear.')
   else reason=tr('这两栏写的内容不支持所查条件。描述和分析不能互换。','The required evidence is missing in the requested field. The two fields are not interchangeable.')
  } else if(filters.some(f=>f.key==='磨损导致异响')) reason=tr('检修记录直接说明了磨损引起异响。','The notes explicitly link wear to the noise.')
  else if(filters.some(f=>f.key==='轴承磨损')) reason=tr('检修分析确认了轴承磨损。','The inspection confirms bearing wear.')
  else reason=tr('描述中的异响或杂音符合条件。','The reported noise matches the requested symptom.')
  const analysis=filters.find(f=>f.field==='analysis')
  const evidence=analysis?.key && (r.facts[analysis.key][0]!=='UNKNOWN' || (analysis.key==='轴承磨损' && state==='suspected'))
  const cause=r.facts['磨损导致异响'][0]==='MATCH'
  const keywords={confirmed:cause?tr('导致','caused'):tr('拆查发现','confirmed'),
    denied:tr('排除','ruled out'),suspected:tr('怀疑','suspects')}
  const phrase=evidence ? keywords[state] : analysis?.term
  addRow(r.id,display(r.description),display(r.analysis)||tr('没有填写','No notes'),status,reason,
    tr('原文','Original')+' · '+r.description+' / '+(r.analysis||'—'),phrase)
 }
}
function memories() {
 $('status').hidden=true
 const at=+$('at').value, known=+$('known').value
 document.querySelector('output[for=at]').value=at
 document.querySelector('output[for=known]').value=known
 const who=$('who').value
 const rows=searchMemory(at,known,who,$('search').value,$('history').checked)
 const current=searchMemory(at,known,'self','',false).find(r=>r.event.slot==='drink'&&r.status==='ACTIVE')
 const drink=current?display(current.event.value):tr('还不知道','Not known yet')
 $('drink').hidden=who!=='self' && who!=='all'
 $('drink').textContent=tr('当时的饮品偏好：','My drink then: ')+drink
 $('count').textContent=tr('找到 '+rows.length+' 条记录',rows.length+(rows.length===1?' record found':' records found'))
 $('hint').textContent=tr('只看时间 '+at+' 前发生、到 '+known+' 已记下的事（含这两个时刻）。点开看原话。','Events through '+at+', recorded by '+known+'. Open a row to read the original words.')
 for(const {event:e,status} of rows) {
  let reason=tr('这句话只代表提到的那个人，不能用来推断别人的偏好。','This statement is about its own subject only.')

  if(e.subject==='assistant') reason=tr('助手的建议不等于我的偏好。','An assistant’s suggestion is not my preference.')
  if(e.id==='m1') reason=status==='SUPERSEDED'?tr('后来有了新的选择，这条偏好暂时不适用。','A newer choice takes precedence.'):tr('这是平常的选择。没有其他生效的选择时，沿用这条。','This usual choice applies while no replacement is in force.')
  if(e.id==='m2') reason=tr('这次只临时喝茶，到时间 30 就结束。','Tea was a temporary choice until time 30.')
  if(e.id==='m3') reason=tr('新选择从时间 40 起生效，时间 41 才记下。','The new choice took effect at 40 and was recorded at 41.')
  addRow(e.id,caption(e.subject)+tr(' · 发生于 ',' · At ')+e.occurred,display(e.utterance),status,reason,
    tr('记于 ','Recorded at ')+e.recorded+' · '+e.utterance,$('search').value.trim()||display(e.value))
 }
}
function update(clear=true) {
 if(clear) $('status').value='all'
 $('results').replaceChildren()
 if(memory) memories()
 else tickets()
 if(!$('results').childElementCount) $('results').append(element('p',memory?
  tr('没有符合条件的记录。试试清空关键词或把时间往后调。','No matching records. Clear the words or move the times forward.'):
  tr('没有符合条件的工单。试试清空一栏或选择全部判断。','No tickets found. Clear a field or show all verdicts.'),'empty'))
}
$('service').onclick=()=>setScene(false)
$('memory').onclick=()=>setScene(true)
$('lang').onclick=()=>{
 const translateInput=(id,words)=>{
  if($('literal').checked) return
  for(const pair of words) if($(id).value===tr(...pair)) { $(id).value=pair[english?0:1]; break }
 }
 translateInput('description',[presets.wear[0]])
 translateInput('analysis',[presets.wear[1],presets.cause[1]])
 english=!english
 setScene(memory)
}
for(const name of Object.keys(presets)) $(name).onclick=()=>preset(name)
$('tea').onclick=()=>times(25)
$('coffee').onclick=()=>times(35)
$('latte').onclick=()=>times(45)
$('delay').onclick=()=>times(45,40)
$('reset').onclick=()=>memory?times(35):preset('wear')
$('status').onchange=()=>update(false)
document.querySelector('form').oninput=e=>{
 if($('sync').checked) {
  if(e.target===$('known')) $('at').value=$('known').value
  else if(e.target===$('at') || e.target===$('sync')) $('known').value=$('at').value
 }
 update()
}
document.querySelector('form').onsubmit=e=>{
 e.preventDefault()
 update()
 $('count').setAttribute('tabindex','-1')
 $('count').focus({preventScroll:true})
 $('count').scrollIntoView({block:'nearest'})
}
preset('wear')
render()
