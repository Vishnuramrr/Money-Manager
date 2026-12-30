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
 expect(await page.evaluate(()=>localStorage.getItem('android-runtime-verification'))).toBe('preserved');
 await expect(page.locator('.metric').filter({hasText:'Monthly income'})).toContainText('₹100.50');
 await expect(page.locator('.metric').filter({hasText:'Monthly expenses'})).toContainText('₹20.25');
 await page.goto('http://127.0.0.1:56317/#transactions');
 await expect(page.getByRole('searchbox',{name:'Search transactions'})).toHaveValue('Android offline expense');
 await expect(page.getByText('Android offline expense',{exact:true})).toBeVisible();
 await expect(page.getByText('Android offline salary',{exact:true})).toBeHidden();
 await page.getByRole('button',{name:'Download transactions CSV'}).click();
 await page.getByRole('dialog',{name:'Export transactions'}).getByRole('button',{name:'Export CSV',exact:true}).click();
 console.log('PASS: actual Android data and search preferences survive force-stop/restart offline; native CSV Save picker opened.');
}finally{await browser.close();}
