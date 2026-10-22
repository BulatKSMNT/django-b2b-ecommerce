const {test} = require('node:test');
const assert = require('node:assert/strict');
const {APIError, createClient, Mutation} = require('../../static/crm/js/api.js');
const json = (status, data) => ({ok: status < 400, status, json: async () => data});

test('session credentials, CSRF and idempotency key are sent on writes', async () => {
    let received;
    const client = createClient({baseUrl:'/api/v1/crm/',csrfToken:()=>'csrf-value',fetchImpl:async (...args) => {received=args; return json(200,{version:2});}});
    const mutation = new Mutation(client,()=> 'stable-key');
    assert.deepEqual(await mutation.send('leads/1/comments/',{text:'<script>x</script>',expected_version:1}),{version:2});
    assert.equal(received[0],'/api/v1/crm/leads/1/comments/');
    assert.equal(received[1].credentials,'same-origin');
    assert.equal(received[1].headers['X-CSRFToken'],'csrf-value');
    assert.equal(received[1].headers['Idempotency-Key'],'stable-key');
    assert.equal(JSON.parse(received[1].body).text,'<script>x</script>');
});
test('double submission shares one request', async () => {
    let finish, requests=0;
    const client={request:()=> {requests++; return new Promise(resolve=>{finish=resolve;});}};
    const mutation=new Mutation(client,()=> 'key');
    const first=mutation.send('leads/1/claim/',{}), second=mutation.send('leads/1/claim/',{});
    assert.equal(first,second); assert.equal(requests,1); finish({version:2}); await first;
});
test('unknown network outcome retries original body and key, even if input object changes', async () => {
    const calls=[]; let offline=true;
    const mutation=new Mutation({request:async (path,params)=>{calls.push(structuredClone(params)); if(offline)throw new APIError('offline'); return {version:2};}},()=> 'original-key');
    const input={text:'Сохранить текст',expected_version:1};
    await assert.rejects(mutation.send('leads/1/comments/',input)); input.text='Changed';
    assert.throws(()=>mutation.send('leads/1/comments/',input)); offline=false;
    await mutation.retry(); assert.equal(calls[1].key,calls[0].key);
    assert.equal(calls[1].body.text,'Сохранить текст'); assert.equal(calls[1].body.expected_version,1);
    assert.equal(mutation.pending,null);
});
test('409 never triggers automatic retry and allows a new key after explicit refresh', async () => {
    let revision=1,calls=0, keys=0;
    const mutation=new Mutation({request:async()=>{calls++; if(revision===1)throw new APIError('conflict',409); return {version:3};}},()=>`key-${++keys}`);
    await assert.rejects(mutation.send('leads/1/transition/',{expected_version:1,status:'in_progress'}));
    assert.equal(calls,1); assert.equal(mutation.pending,null); revision=2;
    await mutation.send('leads/1/transition/',{expected_version:2,status:'in_progress'}); assert.equal(keys,2);
});
test('field validation remains available to the form and does not pin an invalid request', async()=>{
    const client=createClient({baseUrl:'/',csrfToken:()=>'',fetchImpl:async()=>json(400,{error:{message:'Проверьте поля',details:{text:['Обязательное поле.']}}})});
    const mutation=new Mutation(client,()=> 'key');
    await assert.rejects(mutation.send('comments/',{}), error=>error.status===400 && error.details.text[0]==='Обязательное поле.');
    assert.equal(mutation.pending,null);
});
test('session expiry is distinguished from an ordinary role denial',async()=>{
    let expired=0;
    const client=createClient({baseUrl:'/',csrfToken:()=>'',onAuthenticationRequired:()=>expired++,fetchImpl:async()=>json(403,{error:{message:'Вход',details:{authentication_required:true}}})});
    await assert.rejects(client.request('me/')); assert.equal(expired,1);
    const denied=createClient({baseUrl:'/',csrfToken:()=>'',onAuthenticationRequired:()=>expired++,fetchImpl:async()=>json(403,{error:{message:'Запрещено',details:{}}})});
    await assert.rejects(denied.request('team/')); assert.equal(expired,1);
});
test('non-JSON server response and 500 keep the original mutation for safe retry',async()=>{
    for(const response of [{ok:false,status:502,json:async()=>{throw new Error('HTML');}},json(500,{error:{message:'Ошибка',details:{}}})]){
        const client=createClient({baseUrl:'/',csrfToken:()=>'',fetchImpl:async()=>response});
        const mutation=new Mutation(client,()=> 'key'); await assert.rejects(mutation.send('leads/1/comments/',{text:'draft'}));
        assert.equal(mutation.pending.body.text,'draft');
    }
});
test('network timeout aborts once, without automatic duplicate POST',async()=>{
    let count=0;
    const client=createClient({baseUrl:'/',csrfToken:()=>'',timeout:5,fetchImpl:async(url,{signal})=>new Promise((resolve,reject)=>{count++;signal.addEventListener('abort',()=>reject(new Error('abort')));})});
    const mutation=new Mutation(client,()=> 'key'); await assert.rejects(mutation.send('leads/1/claim/',{}));
    assert.equal(count,1); assert.ok(mutation.pending);
});
