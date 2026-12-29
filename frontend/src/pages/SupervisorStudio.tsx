import { Alert, Button, Card, Collapse, Empty, Input, InputNumber, Popconfirm, Progress, Select, Space, Switch, Tag, Typography } from 'antd'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'

type Spec = { id:string; role:string; task:string; criteria:string; depends_on:string[]; tools:string[] }
type Result = { status:string; run_id?:string; answer?:string; error?:string; verification?:{decision:string;issues:string[]}[] }
type Summary = { id:string; task:string; status:string; updated:string }
type Run = Summary & { attempt:number; verify:boolean; active?:string[]; workers:Record<string,Result>; plan?:{workers:Spec[]}; error?:string; final_content?:string }
const base = (import.meta.env.VITE_API_BASE ?? '') + '/api/agent/supervisor'
const labels:Record<string,string> = { planning:'规划中',executing:'执行中',synthesizing:'汇总中',paused:'已暂停',completed:'已完成',failed:'失败',incomplete:'未完成',skipped:'依赖失败',waiting:'等待',needs_review:'待复核',blocked:'已阻止',exhausted:'返工耗尽' }
const live = (status:string) => ['planning','executing','synthesizing'].includes(status)
function badge(status:string) {
  const color = live(status) ? 'processing' : status==='completed' ? 'success' : ['waiting','paused'].includes(status) ? 'default' : 'warning'
  return <Tag color={color}>{labels[status] ?? status}</Tag>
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
      source.onerror=()=>{if(!closed)setError('正在重新连接进度流，可刷新查看最新状态。')}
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
    <Typography.Title level={3}>多 Agent 编排</Typography.Title>
    <Typography.Paragraph type="secondary">给出目标，由主管分配任务。也可以指定成员、依赖与验收标准。</Typography.Paragraph>
    <Card>
      <Input.TextArea aria-label="任务目标" rows={3} maxLength={6000} value={task} onChange={e=>setTask(e.target.value)} placeholder="例如：对比两种知识库检索方案，给出适用条件、风险和验证步骤" />
      <Space wrap style={{margin:'16px 0'}}>
        并发数 <InputNumber min={1} max={4} precision={0} value={limit} onChange={n=>setLimit(n??1)}/>
        独立验收 <Switch checked={verify} onChange={setVerify}/>
        <Select mode="multiple" value={tools} onChange={setTools} style={{minWidth:230}} placeholder="授权工具（默认无）" options={allowed.map(value=>({value}))}/>
        <Button type="primary" loading={busy} disabled={!task.trim()} onClick={()=>submit()}>启动新任务</Button>
      </Space>
      <Collapse ghost items={[{key:'plan',label:plan.trim()?'自定义任务图':'自动规划 · 可展开指定任务图',children:<>
        <Button type="link" onClick={()=>setPlan(JSON.stringify(example,null,2))}>载入双方案评审示例</Button>
        <Button type="link" onClick={()=>setPlan('')}>恢复自动规划</Button>
        <Input.TextArea aria-label="任务图 JSON" rows={8} value={plan} onChange={e=>setPlan(e.target.value)} placeholder="留空自动规划。每个成员的 tools 必须属于上方授权范围。"/>
      </>}]} />
    </Card>
    <Space wrap style={{margin:'20px 0'}}>
      <Select style={{width:360}} placeholder="最近 30 次运行" value={id??undefined} onChange={value=>{setError('');setParams({run:value})}}
        options={history.map(h=>({value:h.id,label:new Date(h.updated).toLocaleString()+' · '+(labels[h.status]??h.status)+' · '+h.task.slice(0,35)}))}/>
      <Button onClick={()=>{setError('');setRefresh(n=>n+1)}}>刷新</Button>
    </Space>
    {error&&<Alert type="error" showIcon title={error}/>}
    {!current ? <Empty description={id?'正在读取运行记录':'启动新任务或选择历史运行'}/> :
      <Card title={<Space wrap>{badge(current.status)}第 {current.attempt} 次执行 · {done}/{specs.length} 已完成</Space>}>
        <Typography.Paragraph>{current.task}</Typography.Paragraph>
        <Space wrap>
          <Tag>{current.verify?'独立验收已开启':'未启用验收'}</Tag>
          {live(current.status) && <Popconfirm title="暂停调度？已发出的调用可能继续计费，结果将被丢弃。" onConfirm={()=>submit('pause')}><Button disabled={busy}>暂停</Button></Popconfirm>}
          {['paused','failed','incomplete'].includes(current.status)&&<>
            <Button loading={busy} type="primary" onClick={()=>submit('resume')}>复用已完成结果并继续</Button>
            <Popconfirm title="重新生成任务图并重跑所有成员？" onConfirm={()=>submit('resume?replan=true')}><Button disabled={busy}>重新规划</Button></Popconfirm>
          </>}
        </Space>
        <Progress percent={specs.length?Math.round(done*100/specs.length):0} showInfo={false}/>
        {current.error&&<Alert type="warning" title={current.error}/>}
        {specs.length>0&&<Collapse items={specs.map(s=>{
          const result=current.workers[s.id]
          const status=result?.status??(current.status==='paused'?'paused':current.active?.includes(s.id)?'executing':'waiting')
          return {key:s.id,label:<Space wrap>{badge(status)}<strong>{s.role}</strong> {s.id} {s.depends_on.length?'← '+s.depends_on.join(' + '):'· 独立任务'}</Space>,children:<>
            <p>{s.task}</p><p>验收标准　{s.criteria}</p><p>可用工具　{s.tools.join('、')||'无'}</p>
            {result?.run_id&&<Typography.Text copyable>{result.run_id}</Typography.Text>}
            {result?.verification?.map((v,i)=><p key={i}>第 {i+1} 次验收 · {v.decision} {v.issues.join('；')}</p>)}
            {result?.error&&<Alert type="warning" title={result.error}/>}
            <Typography.Paragraph style={{whiteSpace:'pre-wrap'}}>{result?.answer}</Typography.Paragraph>
          </>}
        })}/>}
        {current.final_content&&<><Typography.Title level={4}>综合结果</Typography.Title><Typography.Paragraph copyable style={{whiteSpace:'pre-wrap'}}>{current.final_content}</Typography.Paragraph></>}
      </Card>}
  </div>
}
