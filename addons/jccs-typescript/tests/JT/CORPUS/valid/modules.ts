#!/usr/bin/env node
/// <reference types="node" />
// @ts-check
import fs, {readFileSync as read, type Stats} from 'node:fs';
import * as path from 'node:path';
import type {Config} from './config';
import type Default from './default';
import {type Logger, default as createLogger} from './logger';
import './polyfills';
import data from './data.json' with {type: 'json'};
import legacy = require('legacy-module');
import Alias = Geometry.Shapes;
import type from './type-named-default';
import {'string-name' as stringName} from './strings';

export * from './reexported';
export * as utils from './utils';
export type * from './types';
export {read, path};
export {default} from './default';
export {default as Logger2, type Logger as LoggerType} from './logger';
export type {Config};
export const VERSION = '1.0.0';
export let mutable = 0;
export function helper(): void {}
export async function load(): Promise<void> {}
export class Service {}
export abstract class Base {}
export interface Shape {}
export type Shapes = Shape[];
export enum Color { Red, Green }
export const enum Size { Small }
export namespace Space {}
export declare const declared: number;
export declare function declaredFunction(): void;
export import Exported = Geometry.Shapes;

namespace Geometry.Shapes {
  export const unit = 1;
}

const dynamic = await import('./lazy');
const meta = import.meta.url;
const {default: lazyDefault, ...others} = await import(`./plugins/${dynamic.name}`);

export default function main(argv: readonly string[] = process.argv): number {
  const file = path.join(__dirname, argv[2] ?? 'input.txt');
  const content = read(file, 'utf8');
  fs.writeFileSync(file + '.bak', content);
  return content.length + legacy.count + data.size + stringName.length + others.length + (lazyDefault ? 1 : 0) + meta.length;
}
