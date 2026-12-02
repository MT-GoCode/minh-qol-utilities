import './seed.js';
import * as THREE_CORE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';
import * as d3 from 'd3';
import p5 from 'p5';
import { gsap } from 'gsap';
import { MorphSVGPlugin } from 'gsap/MorphSVGPlugin';
import { DrawSVGPlugin } from 'gsap/DrawSVGPlugin';
import { MotionPathPlugin } from 'gsap/MotionPathPlugin';
import * as SunCalc from 'suncalc';
import katex from 'katex';
import renderMathInElement from 'katex/contrib/auto-render';
import 'katex/contrib/copy-tex';

gsap.registerPlugin(MorphSVGPlugin, DrawSVGPlugin, MotionPathPlugin);

Object.assign(window, {
  THREE: { ...THREE_CORE, OrbitControls, CSS2DRenderer, CSS2DObject },
  d3, p5, gsap, MorphSVGPlugin, DrawSVGPlugin, MotionPathPlugin, SunCalc, katex, renderMathInElement,
});

Math.random.seed(0);
