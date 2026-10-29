const path=require('node:path');
module.exports={testDir:__dirname,testMatch:['generation-state.spec.cjs'],timeout:180000,workers:1,reporter:'line',outputDir:path.resolve(__dirname,'../.state/generation-state/results')};
