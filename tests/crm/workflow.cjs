const assert = require('node:assert/strict');
const {createClient,Mutation} = require('../../static/crm/js/api.js');
const base = process.env.CRM_TEST_BASE_URL;
const client = (session, token) => createClient({baseUrl:base+'/api/v1/crm/',csrfToken:()=>token,
    fetchImpl:(url,options)=>fetch(url,{...options,headers:{...options.headers,Cookie:`sessionid=${session}; csrftoken=${token}`}})});
const manager = client(process.env.CRM_TEST_MANAGER_SESSION,process.env.CRM_TEST_MANAGER_CSRF);
const supervisor = client(process.env.CRM_TEST_SUPERVISOR_SESSION,process.env.CRM_TEST_SUPERVISOR_CSRF);
const send = (api,path,body,method) => new Mutation(api).send(path,body,method);
(async()=>{
    const me=await manager.request('me/');
    const created=await fetch(base+'/api/v1/leads/contact/',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fullname:'Сквозной клиент',email:'workflow@example.com',phone_number:'+79991234567',comment:'<img src=x onerror=alert(1)>',agree_to_policy:true})});
    assert.equal(created.status,201); const lead=await created.json(); const path=`leads/${lead.id}/`;
    const queue=await manager.request('queue/?search='+lead.id); assert.equal(queue.count,1);
    assert.equal(queue.results[0].fullname,undefined); assert.equal(queue.results[0].phone_number,undefined);
    await assert.rejects(manager.request(path),e=>e.status===404);
    const attempts=await Promise.allSettled([
        send(supervisor,path+'assign/',{expected_version:1,assignee_id:me.user_id}),
        send(supervisor,path+'assign/',{expected_version:1,assignee_id:Number(process.env.CRM_TEST_OTHER_ID)})
    ]);
    assert.equal(attempts.filter(v=>v.status==='fulfilled').length,1);
    assert.equal(attempts.find(v=>v.status==='rejected').reason.status,409);
    let card=await supervisor.request(path);
    if(card.assignee_id!==me.user_id) await send(supervisor,path+'assign/',{expected_version:card.version,assignee_id:me.user_id});
    card=await manager.request(path); assert.equal(card.status,'assigned');
    const token='workflow-comment-key', body={expected_version:card.version,text:'Текст <script>не выполняется</script>'};
    const receipt=await manager.request(path+'comments/',{method:'POST',body,key:token});
    assert.deepEqual(await manager.request(path+'comments/',{method:'POST',body,key:token}),receipt);
    assert.equal((await manager.request(path+'comments/')).count,1);
    await assert.rejects(manager.request(path+'transition/',{method:'POST',key:'stale',body:{expected_version:card.version,status:'in_progress'}}),e=>e.status===409);
    card=await manager.request(path);
    await send(manager,path+'transition/',{expected_version:card.version,status:'in_progress'});
    card=await manager.request(path);
    await send(manager,path+'interactions/',{expected_version:card.version,channel:'phone',direction:'outbound',result:'success',description:'Потребность подтверждена'});
    card=await manager.request(path); assert.equal(card.status,'in_progress'); assert.equal(card.sla.response.state,'met');
    for(const status of ['contacted','qualified']){await send(manager,path+'transition/',{expected_version:card.version,status});card=await manager.request(path);}
    await send(manager,path+'next-action/',{expected_version:card.version,next_action:'Подготовить предложение',next_action_at:new Date(Date.now()+3600000).toISOString()},'PATCH');
    card=await manager.request(path); const cycle=card.current_cycle.id;
    await send(manager,path+'transition/',{expected_version:card.version,status:'completed',result:'Договор согласован'});
    card=await manager.request(path); assert.equal(card.status,'completed'); assert.equal(card.current_cycle,null);
    await send(manager,path+'reopen/',{expected_version:card.version,reason:'Повторное обращение'});
    card=await manager.request(path); assert.equal(card.status,'assigned'); assert.notEqual(card.current_cycle.id,cycle); assert.equal(card.next_action_at,null);
    assert.equal(card.scoring.state,'pending'); assert.equal((await manager.request(path+'interactions/')).count,1);
    assert.ok((await manager.request(path+'timeline/')).count>=10);
    assert.equal((await manager.request('queue/?search='+lead.id)).count,0);
    const invalidCsrf=client(process.env.CRM_TEST_MANAGER_SESSION,'wrong');
    await assert.rejects(invalidCsrf.request(path+'comments/',{method:'POST',body:{text:'not allowed',expected_version:card.version},key:'csrf-invalid'}),e=>e.status===403);
    console.log('CRM workflow OK: public form, private queue, concurrent assignment, idempotency, contact, SLA, qualification, close, reopen, CSRF');
})().catch(error=>{console.error(error);process.exitCode=1;});
