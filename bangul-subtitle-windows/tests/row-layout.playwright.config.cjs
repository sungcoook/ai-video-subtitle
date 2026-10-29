const path=require('node:path');
module.exports={testDir:__dirname,testMatch:['row-layout.spec.cjs'],timeout:180000,workers:1,reporter:'line',outputDir:path.resolve(__dirname,'../.state/row-layout/results')};
