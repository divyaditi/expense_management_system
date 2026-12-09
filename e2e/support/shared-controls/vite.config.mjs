import { fileURLToPath } from 'node:url';

const frontendModules = new URL('../../.tmp/frontend/node_modules/', import.meta.url);

export default {
  esbuild: { jsx: 'automatic' },
  resolve: {
    alias: Object.fromEntries(['react', 'react-dom', 'bootstrap'].map(name => [
      name, fileURLToPath(new URL(name, frontendModules)),
    ])),
  },
};
