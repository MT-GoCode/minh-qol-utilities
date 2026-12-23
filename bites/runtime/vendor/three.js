import * as THREE_CORE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';

window.THREE = { ...THREE_CORE, OrbitControls, CSS2DRenderer, CSS2DObject };
