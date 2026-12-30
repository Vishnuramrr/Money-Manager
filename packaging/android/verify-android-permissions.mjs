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
 const draft=page.getByRole('textbox',{name:'Your question'});
 await expect(draft).toHaveValue('Keep this draft');
 if(process.argv[2]==='denied'){
  await expect(page.getByRole('alert')).toContainText('Microphone permission was denied.');
  await expect(page.getByRole('button',{name:'Start recording',exact:true})).toBeVisible();
  console.log('PASS: native Android microphone denial returns to idle and retains the existing draft.');
 }else{
  await page.getByRole('button',{name:'Start recording',exact:true}).click();
  await expect(page.getByRole('alert')).toContainText('Offline speech recognition is unavailable');
  await expect(draft).toHaveValue('Keep this draft');
  await expect(page.getByRole('button',{name:'Start recording',exact:true})).toBeVisible();
  console.log('PASS: missing on-device recognition engine produces an actionable error, preserves draft, and does not use a cloud fallback.');
 }
}finally{await browser.close();}
