import { Alert, Button, Card, Collapse, Empty, Input, InputNumber, Popconfirm, Progress, Select, Space, Switch, Typography } from 'antd'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

import PageHeader from '../components/PageHeader'
import StatusBadge from '../components/StatusBadge'
import { useLocaleStore, useT } from '../i18n'

type Spec = { id:string; role:string; task:string; criteria:string; depends_on:string[]; tools:string[] }
type Result = { status:string; run_id?:string; answer?:string; error?:string; verification?:{decision:string;issues:string[]}[] }
type Summary = { id:string; task:string; status:string; updated:string }
type Run = Summary & { attempt:number; verify:boolean; active?:string[]; workers:Record<string,Result>; plan?:{workers:Spec[]}; error?:string; final_content?:string }
const base = (import.meta.env.VITE_API_BASE ?? '') + '/api/agent/supervisor'
const statusLabels: Record<string, Record<string, string>> = {
  zh: { planning: '规划中', executing: '执行中', synthesizing: '汇总中', paused: '已暂停', completed: '已完成', failed: '失败', incomplete: '未完成', skipped: '依赖失败', waiting: '等待', needs_review: '待复核', blocked: '已阻止', exhausted: '返工耗尽' },
  en: { planning: 'Planning', executing: 'Executing', synthesizing: 'Synthesizing', paused: 'Paused', completed: 'Completed', failed: 'Failed', incomplete: 'Incomplete', skipped: 'Dependency failed', waiting: 'Waiting', needs_review: 'Needs review', blocked: 'Blocked', exhausted: 'Rework exhausted' },
}
const live = (status:string) => ['planning','executing','synthesizing'].includes(status)
function statusText(status:string) {
  return statusLabels[useLocaleStore.getState().locale][status] ?? status
}
async function api<T>(path:string, body?:unknown):Promise<T> {
  const res=await fetch(base+path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
  const data=await res.json()
  if(!res.ok) throw new Error(JSON.stringify(data.detail ?? data))
  return data
}
const example = {workers:[
  {id:'a',role:'方案设计',task:'提出首选方案',criteria:'说明适用条件和成本'},
  {id:'b',role:'独立研究',task:'提出备选方案',criteria:'说明技术约束和风险'},
  {id:'c',role:'评审',task:'对比两个方案并推荐',criteria:'给出选择理由与验证步骤',depends_on:['a','b']}
]}

export default function SupervisorStudio() {
  const { t } = useT()
  const [params,setParams]=useSearchParams()
  const id=params.get('run')
  const [task,setTask]=useState('')
  const [plan,setPlan]=useState('')
  const [limit,setLimit]=useState(3)
  const [verify,setVerify]=useState(true)
  const [tools,setTools]=useState<string[]>([])
  const [allowed,setAllowed]=useState<string[]>([])
  const [history,setHistory]=useState<Summary[]>([])
  const [run,setRun]=useState<Run>()
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const [refresh,setRefresh]=useState(0)
  useEffect(()=>{
    let closed=false
    let source:EventSource|undefined
    const fail=(e:unknown)=>{if(!closed)setError(String(e))}
    function recent(){api<Summary[]>('/runs').then(x=>{if(!closed)setHistory(x)}).catch(fail)}
    recent()
    api<string[]>('/tools').then(x=>{if(!closed)setAllowed(x)}).catch(fail)
    if(id) api<Run>('/runs/'+encodeURIComponent(id)).then(x=>{
      if(closed)return
      setRun(x)
      if(!live(x.status))return
      source=new EventSource(base+'/runs/'+x.id+'/events')
      source.onmessage=e=>{
        if(closed)return
        const next:Run=JSON.parse(e.data)
        setRun(next)
        setError('')
        if(!live(next.status)){source?.close(); recent()}
      }
      source.onerror=()=>{if(!closed)setError(t('supervisor.reconnecting'))}
    }).catch(fail)
    return ()=>{closed=true;source?.close()}
  },[id,refresh])
  const current=run?.id===id ? run : undefined
  const specs=current?.plan?.workers ?? []
  const done=specs.filter(s=>current?.workers[s.id]?.status==='completed').length
  async function submit(action=''){
    setBusy(true)
    setError('')
    try {
      const next=await api<Run>(action?'/runs/'+current?.id+'/'+action:'/runs',action?{}:{
        task, max_concurrency:limit,verify,tool_allowlist:tools,plan:plan.trim()?JSON.parse(plan):null
      })
      setRun(next)
      setParams({run:next.id})
      setRefresh(n=>n+1)
    } catch(e){setError(String(e))} finally{setBusy(false)}
  }
  return <div style={{maxWidth:1200,margin:'0 auto'}}>
    <PageHeader
      title={t('supervisor.title')}
      description={t('supervisor.desc')}
      extra={<Button onClick={()=>{setError('');setRefresh(n=>n+1)}}>{t('common.refresh')}</Button>}
    />
    <Card size="small">
      <Input.TextArea aria-label={t('supervisor.taskGoal')} rows={3} maxLength={6000} value={task} onChange={e=>setTask(e.target.value)} placeholder={t('supervisor.taskPlaceholder')} />
      <Space wrap style={{margin:'16px 0'}}>
        {t('supervisor.concurrency')} <InputNumber min={1} max={4} precision={0} value={limit} onChange={n=>setLimit(n??1)}/>
        {t('supervisor.verify')} <Switch checked={verify} onChange={setVerify}/>
        <Select mode="multiple" value={tools} onChange={setTools} style={{minWidth:230}} placeholder={t('supervisor.tools')} options={allowed.map(value=>({value}))}/>
        <Button type="primary" loading={busy} disabled={!task.trim()} onClick={()=>submit()}>{t('supervisor.start')}</Button>
      </Space>
      <Collapse ghost items={[{key:'plan',label:plan.trim()?t('supervisor.customPlan'):t('supervisor.autoPlanHint'),children:<>
        <Button type="link" onClick={()=>setPlan(JSON.stringify(example,null,2))}>{t('supervisor.loadExample')}</Button>
        <Button type="link" onClick={()=>setPlan('')}>{t('supervisor.autoPlan')}</Button>
        <Input.TextArea aria-label={t('supervisor.planJson')} rows={8} value={plan} onChange={e=>setPlan(e.target.value)} placeholder={t('supervisor.planPlaceholder')}/>
      </>}]} />
    </Card>
    <Space wrap style={{margin:'16px 0'}}>
      <Select style={{width:360}} placeholder={t('supervisor.recentRuns')} value={id??undefined} onChange={value=>{setError('');setParams({run:value})}}
        options={history.map(h=>({value:h.id,label:new Date(h.updated).toLocaleString()+' · '+statusText(h.status)+' · '+h.task.slice(0,35)}))}/>
    </Space>
    {error&&<Alert type="error" showIcon title={error}/>}
    {!current ? <Empty description={id?t('supervisor.loadingRun'):t('supervisor.emptyHint')}/> :
      <Card size="small" title={<Space wrap><StatusBadge status={current.status} text={statusText(current.status)}/>{t('supervisor.attempt', { n: current.attempt })} · {done}/{specs.length} {t('supervisor.doneCount')}</Space>}>
        <Typography.Paragraph>{current.task}</Typography.Paragraph>
        <Space wrap>
          <StatusBadge status={current.verify?'available':'unknown'} text={current.verify?t('supervisor.verifyOn'):t('supervisor.verifyOff')}/>
          {live(current.status) && <Popconfirm title={t('supervisor.pauseConfirm')} onConfirm={()=>submit('pause')}><Button disabled={busy}>{t('supervisor.pause')}</Button></Popconfirm>}
          {['paused','failed','incomplete'].includes(current.status)&&<>
            <Button loading={busy} type="primary" onClick={()=>submit('resume')}>{t('supervisor.resume')}</Button>
            <Popconfirm title={t('supervisor.replanConfirm')} onConfirm={()=>submit('resume?replan=true')}><Button disabled={busy}>{t('supervisor.replan')}</Button></Popconfirm>
          </>}
        </Space>
        <Progress percent={specs.length?Math.round(done*100/specs.length):0} showInfo={false}/>
        {current.error&&<Alert type="warning" showIcon title={current.error}/>}
        {specs.length>0&&<Collapse items={specs.map(s=>{
          const result=current.workers[s.id]
          const status=result?.status??(current.status==='paused'?'paused':current.active?.includes(s.id)?'executing':'waiting')
          return {key:s.id,label:<Space wrap><StatusBadge status={status} text={statusText(status)}/><strong>{s.role}</strong> {s.id} {s.depends_on.length?'← '+s.depends_on.join(' + '):'· '+t('supervisor.standalone')}</Space>,children:<>
            <p>{s.task}</p><p>{t('supervisor.criteria')}　{s.criteria}</p><p>{t('supervisor.allowedTools')}　{s.tools.join('、')||t('common.none')}</p>
            {result?.run_id&&<Typography.Text copyable>{result.run_id}</Typography.Text>}
            {result?.verification?.map((v,i)=><p key={i}>{t('supervisor.verdictN', { n: i + 1 })} · {v.decision} {v.issues.join('；')}</p>)}
            {result?.error&&<Alert type="warning" showIcon title={result.error}/>}
            <Typography.Paragraph style={{whiteSpace:'pre-wrap'}}>{result?.answer}</Typography.Paragraph>
          </>}
        })}/>}
        {current.final_content&&<Card size="small" style={{marginTop:16}} title={t('supervisor.final')}>
          <Typography.Paragraph copyable style={{whiteSpace:'pre-wrap',margin:0}}>{current.final_content}</Typography.Paragraph>
        </Card>}
      </Card>}
  </div>
}
