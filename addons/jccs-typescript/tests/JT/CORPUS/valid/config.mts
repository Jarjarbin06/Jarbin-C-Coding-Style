import {defineConfig} from './define.mjs';

export interface BuildOptions {
  outDir: string;
  minify: boolean;
  target: 'es2022' | 'esnext';
}

const defaults: BuildOptions = {outDir: 'dist', minify: false, target: 'es2022'};

export default defineConfig({
  ...defaults,
  minify: process.env.NODE_ENV === 'production',
});
