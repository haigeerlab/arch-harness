import assert from 'node:assert/strict';
import { greet } from '../src/index.ts';

assert.equal(greet('world'), 'hello world');
