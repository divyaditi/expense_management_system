const { copyFileSync, readFileSync, writeFileSync } = require('node:fs');
const { join } = require('node:path');

const [source, target] = process.argv.slice(2);
const { name, version, private: isPrivate, type, scripts, dependencies, devDependencies } =
  JSON.parse(readFileSync(join(source, 'package.json'), 'utf8'));

writeFileSync(join(target, 'package.json'), JSON.stringify({
  name, version, private: isPrivate, type, scripts, dependencies,
  devDependencies: { vite: devDependencies.vite, '@vitejs/plugin-react': devDependencies['@vitejs/plugin-react'] },
}, null, 2));
copyFileSync(join(source, 'package-lock.json'), join(target, 'package-lock.json'));
