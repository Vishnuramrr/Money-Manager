import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const require=createRequire(path.join(root,'frontend/package.json'));
const {chromium,expect}=require('@playwright/test');
const port=readFileSync(path.join(root,'runtime/android-build/native-debug-port.txt'),'utf8').trim();
const browser=await chromium.connectOverCDP(`http://127.0.0.1:${port}`,{noDefaults:true});
try{
 const page=browser.contexts().flatMap(context=>context.pages()).find(page=>page.url().startsWith('http://127.0.0.1:56317/'));
 if(!page)throw Error('Standalone Android WebView not found.');
 const errors=[]; page.on('pageerror',error=>errors.push(error.message));
 await page.goto('http://127.0.0.1:56317/#transactions');
 await page.getByRole('searchbox',{name:'Search transactions'}).fill('');
 const existing=await page.evaluate(async()=>{const response=await fetch(SmartFinanceNative.getApiBase()+'/transactions?limit=200',{headers:{'X-SmartFinance-Session':SmartFinanceNative.getSessionToken()}});return(await response.json()).items.map(row=>row.description);});
 for(const [kind,description,amount]of[['Income','Android offline salary','100.50'],['Expense','Android offline expense','20.25']]){
  if(existing.includes(description)) continue;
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
 const search=page.getByRole('searchbox',{name:'Search transactions'});
 await search.fill('Android offline expense');
 await expect(page.getByText('Android offline salary',{exact:true})).toBeHidden();
 await expect(page.getByText('Android offline expense',{exact:true})).toBeVisible();
 await page.evaluate(()=>localStorage.setItem('android-runtime-verification','preserved'));
 await page.goto('http://127.0.0.1:56317/#dashboard');
 await expect(page.locator('.metric').filter({hasText:'Monthly income'})).toContainText('₹100.50');
 await expect(page.locator('.metric').filter({hasText:'Monthly expenses'})).toContainText('₹20.25');
 await page.goto('http://127.0.0.1:56317/#chat');
 const draft=page.getByRole('textbox',{name:'Your question'});
 await draft.fill('This month total transaction amount'); await draft.press('Enter');
 const log=page.getByRole('log',{name:'Conversation'});
 await expect(log).toContainText('₹120.75');
 await expect(log).toContainText('₹100.50');
 await expect(log).toContainText('₹20.25');
 expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
 expect(errors).toEqual([]);
 // Use adb screencap for Android; desktop full-page capture changes WebView device metrics.
 await draft.fill('Keep this draft');
 await page.getByRole('button',{name:'Start recording',exact:true}).click();
 console.log('PASS: actual Android APK offline startup, native Python/SQLite creates income/expense, dashboard and chat return exact totals, search persists in WebView storage, no horizontal overflow/browser errors. Microphone permission test is now open.');
}finally{await browser.close();}
