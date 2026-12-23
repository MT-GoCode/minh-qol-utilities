import './seed.js';
import { gsap } from 'gsap';
import { MorphSVGPlugin } from 'gsap/MorphSVGPlugin';
import { DrawSVGPlugin } from 'gsap/DrawSVGPlugin';
import { MotionPathPlugin } from 'gsap/MotionPathPlugin';
import katex from 'katex';
import renderMathInElement from 'katex/contrib/auto-render';

gsap.registerPlugin(MorphSVGPlugin, DrawSVGPlugin, MotionPathPlugin);
Object.assign(window, { gsap, MorphSVGPlugin, DrawSVGPlugin, MotionPathPlugin, katex, renderMathInElement });
