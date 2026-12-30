import { fileURLToPath } from 'node:url';
import path from 'node:path';
const here=path.dirname(fileURLToPath(import.meta.url));
const root=path.resolve(here,'../../../frontend');
export default {
 resolve:{alias:{react:path.resolve(root,"node_modules/react")}},
 root,
 oxc: {jsx:{runtime:'automatic'}},
 plugins: [{name:'android-platform-adapters',enforce:'pre',
  resolveId(source,importer) {
   if (!importer) return null;
   const resolved=path.resolve(path.dirname(importer),source).replaceAll('\\','/');
   if (resolved===path.resolve(root,'src/api').replaceAll('\\','/') || resolved===path.resolve(root,'src/api.js').replaceAll('\\','/')) return path.resolve(here,'api.js');
   if (source==='./useVoice' && importer.replaceAll('\\','/').endsWith('/src/pages/Chat.jsx')) return path.resolve(here,'useVoice.js');
  },
  transform(code,id) {
   if(id.replaceAll('\\','/').endsWith('/src/pages/Chat.jsx')) return code.replace('Local chat · Read-only ledger access','On-device chat · Private phone ledger').replace('>Male</option>','>Lower tone</option>').replace('>Female</option>','>Higher tone</option>');
  }
 }],
 build:{outDir:path.resolve(here,'../app/src/main/assets/web'),emptyOutDir:true}
};
