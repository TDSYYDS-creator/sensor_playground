const path=require('node:path');
require('../../.tools/twin-build/node_modules/esbuild').buildSync({entryPoints:[path.join(__dirname,'viewer.js')],bundle:true,format:'iife',minify:true,nodePaths:[path.join(__dirname,'../../.tools/twin-build/node_modules')],outfile:path.join(__dirname,'../public/digital-twin.bundle.js')});
