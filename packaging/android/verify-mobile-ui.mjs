import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {once} from 'node:events';
import {createRequire} from 'node:module';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const require=createRequire(path.join(root,'frontend/package.json'));
const {chromium,expect}=require('@playwright/test');
const server=spawn(path.join(root,'.venv/Scripts/python.exe'),['-B','packaging/android/mobile_ui_server.py'],{cwd:root,stdio:['ignore','pipe','pipe']});
let buffer='';
const setup=await new Promise((resolve,reject)=>{
 const timer=setTimeout(()=>reject(Error('Mobile test server did not start')),20000);
 server.stdout.on('data',data=>{buffer+=data;if(buffer.includes('\n')){clearTimeout(timer);try{resolve(JSON.parse(buffer.split('\n')[0]));}catch(error){reject(error);}}});
 server.on('error',reject); server.on('exit',code=>{if(!buffer)reject(Error('Mobile server exited: '+code));});
 server.stderr.on('data',data=>process.stderr.write(data));
});
const browser=await chromium.launch({channel:'msedge',headless:true});
try {
 const context=await browser.newContext({viewport:{width:390,height:844},hasTouch:true,isMobile:true});
 await context.addInitScript(({url,token})=>{
  const event=(type,text='',id=null)=>window.dispatchEvent(new CustomEvent('smartfinance-voice',{detail:{type,text,id}}));
  window.SmartFinanceNative={getApiBase:()=>url+'api',getSessionToken:()=>token,
   startCapture:()=>setTimeout(()=>event('recording'),0),stopCapture:()=>setTimeout(()=>event('transcript','This month total transaction amount'),0),
   cancelCapture:()=>setTimeout(()=>event('cancelled'),0),stopSpeaking:()=>{},speak:(id)=>setTimeout(()=>event('spoken','',id),10)};
 },setup);
 const page=await context.newPage();
 const failures=[];page.on('pageerror',error=>failures.push(error.message));
 await page.goto(setup.url+'#transactions');
 for(const [kind,description,amount]of[['Income','Phone salary','100.50'],['Expense','Phone expense','20.25']]){
  await page.getByRole('button',{name:'New transaction'}).click();
  const dialog=page.getByRole('dialog');
  await dialog.getByRole('radio',{name:kind,exact:true}).check();
  await dialog.getByLabel('Description').fill(description);
  await dialog.getByLabel('Amount (₹)').fill(amount);
  await dialog.getByRole('combobox',{name:'Account',exact:true}).selectOption({label:'Bank'});
  await dialog.getByRole('combobox',{name:'Category',exact:true}).selectOption({index:1});
  await dialog.getByRole('button',{name:'Save transaction'}).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText(description,{exact:true})).toBeVisible();
 }
 await page.goto(setup.url+'#dashboard');
 await expect(page.locator('.metric').filter({hasText:'Monthly income'})).toContainText('₹100.50');
 await expect(page.locator('.metric').filter({hasText:'Monthly expenses'})).toContainText('₹20.25');
 await page.goto(setup.url+'#accounts');
 await expect(page.getByRole('region',{name:'Account list',exact:true})).toBeVisible();
 await page.goto(setup.url+'#chat');
 const draft=page.getByRole('textbox',{name:'Your question'});
 await draft.fill('This month total transaction amount');
 await draft.press('Enter');
 const facts=page.getByRole('definition').filter({hasText:'₹120.75'});
 await expect(page.getByRole('log',{name:'Conversation'})).toContainText('₹120.75');
 await expect(page.getByRole('log',{name:'Conversation'})).toContainText('₹100.50');
 await expect(page.getByRole('log',{name:'Conversation'})).toContainText('₹20.25');
 await page.getByRole('button',{name:'Start recording',exact:true}).click();
 await page.getByRole('button',{name:'Stop recording',exact:true}).click();
 await expect(draft).toHaveValue('This month total transaction amount');
 await expect(page.getByRole('button',{name:'Start recording',exact:true})).toBeVisible();
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 await page.screenshot({path:path.join(root,'runtime/android-build/android-chat-ui.png'),fullPage:true});
 await page.goto(setup.url+'#calculator');
 await expect(page.getByRole('main').getByRole('button',{name:'7',exact:true})).toBeVisible();
 expect(failures).toEqual([]);
 console.log('PASS: Android UI bundle at 390px; create income/expense, SQL-backed dashboard/chat totals, accounts, calculator, native voice UI events, no horizontal overflow or browser errors. Native microphone audio is not simulated as a real-device test.');
}finally{await browser.close();server.kill();}
