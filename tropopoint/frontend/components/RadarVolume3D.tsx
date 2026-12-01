"use client";

import { memo, useEffect, useMemo, useRef, useState, type MutableRefObject } from "react";
import { Canvas, useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { GizmoHelper, Grid, Html, OrbitControls, OrthographicCamera, PerspectiveCamera, useGizmoContext } from "@react-three/drei";
import * as THREE from "three";
import { useLowPower } from "../lib/low-power";
import { beamPoint, groundRangeAndBearing } from "../lib/beam";
import { formatDistance, type UnitSystem } from "../lib/units";
import type { ProductInfo, Station, VolumeMetadata, VolumeSweep } from "../lib/api";
import { buildInterpolatedSweeps, type VolumeSweepData } from "../lib/volume-fill";

export type DisplayMode = "shaded" | "wireframe" | "points";

type SweepGeometry = {
  mesh: { positions: Float32Array; colors: Float32Array; cellIndices: Uint32Array; indices: Uint32Array } | null;
  points: { positions: Float32Array; colors: Float32Array; cellIndices: Uint32Array } | null;
};

type GeometryMode = "mesh" | "points";

// More points than this are visually redundant at viewport resolution and can exhaust a
// software or low-power WebGL implementation when many layers are visible together.
const MAX_RENDERED_POINTS = 300_000;
const SKIP_RAYCAST: THREE.Object3D["raycast"] = () => undefined;

type Tooltip = {
  x: number;
  y: number;
  rangeM: number;
  azimuthDeg: number;
  beamAglM: number;
  beamMslM: number | null;
  productValue: number;
  interpolated: boolean;
};

type PickContext = { sweep: VolumeSweep; bytes: Uint8Array; interpolated?: boolean };

function FirstFrame({ onRendered }: { onRendered?: () => void }) {
  const reported = useRef(false);
  useFrame(() => {
    if (!reported.current) { reported.current = true; onRendered?.(); }
  });
  return null;
}

function CompassHead({ label, color, position }: { label: string; color: string; position: [number, number, number] }) {
  const { gl } = useThree();
  const { tweenCamera } = useGizmoContext();
  const texture = useMemo(() => {
    const canvas = document.createElement("canvas");
    canvas.width = 64;
    canvas.height = 64;
    const context = canvas.getContext("2d");
    if (!context) return null;
    context.beginPath();
    context.arc(32, 32, 18, 0, Math.PI * 2);
    context.fillStyle = color;
    context.fill();
    context.fillStyle = "#1b1b1b";
    context.font = "600 18px Inter, Arial, sans-serif";
    context.textAlign = "center";
    context.textBaseline = "middle";
    context.fillText(label, 32, 33);
    const next = new THREE.CanvasTexture(canvas);
    next.anisotropy = gl.capabilities.getMaxAnisotropy() || 1;
    return next;
  }, [color, gl, label]);
  useEffect(() => () => texture?.dispose(), [texture]);
  if (!texture) return null;
  function selectView(event: ThreeEvent<PointerEvent>) {
    tweenCamera(event.object.position);
    event.stopPropagation();
  }
  return (
    <sprite position={position} scale={1.05} onPointerDown={selectView}>
      <spriteMaterial map={texture} alphaTest={0.3} toneMapped={false} />
    </sprite>
  );
}

/** Geographic orientation in the radar's ENU frame. The scene uses y-up internally,
 *  but the vertical head is labelled Z because this widget describes map coordinates. */
function CompassGizmo() {
  const east = "#f39268";
  const north = "#70e17b";
  const altitude = "#58b4ff";
  return (
    <group scale={40}>
      <mesh scale={[1.6, 0.05, 0.05]}><boxGeometry /><meshBasicMaterial color={east} toneMapped={false} /></mesh>
      <mesh position={[0, 0.4, 0]} scale={[0.05, 0.8, 0.05]}><boxGeometry /><meshBasicMaterial color={altitude} toneMapped={false} /></mesh>
      <mesh scale={[0.05, 0.05, 1.6]}><boxGeometry /><meshBasicMaterial color={north} toneMapped={false} /></mesh>
      <CompassHead label="E" color={east} position={[1, 0, 0]} />
      <CompassHead label="W" color={east} position={[-1, 0, 0]} />
      <CompassHead label="Z" color={altitude} position={[0, 1, 0]} />
      <CompassHead label="N" color={north} position={[0, 0, 1]} />
      <CompassHead label="S" color={north} position={[0, 0, -1]} />
    </group>
  );
}

/** The single inverse quantization path used by both color selection and hover readout. */
function valueForQuantized(quantized: number, valueMin: number, valueMax: number): number {
  return valueMin + ((quantized - 1) / 254) * (valueMax - valueMin);
}

/** Mirrors the backend's np.digitize(value, breaks) bucket assignment against
 *  product.colors, so the mesh's palette can never disagree with the legend. */
function colorFor(quantized: number, product: ProductInfo, valueMin: number, valueMax: number): number[] {
  const value = valueForQuantized(quantized, valueMin, valueMax);
  let index = 0;
  while (index < product.breaks.length && value >= product.breaks[index]) index += 1;
  return product.colors[index] ?? product.colors[product.colors.length - 1];
}

/** Regrids one decimated, quantized sweep into scene-space vertices via the exact
 *  `beamPoint` forward model, plus an index buffer that emits a quad only when all four
 *  corners clear the threshold — so weak returns produce no geometry rather than
 *  transparent geometry. Scene axes are three.js's native y-up: ground plane in x/z,
 *  true beam height in km in y — vertical exaggeration is a display transform applied to
 *  the mesh group, deliberately not baked in here, so dragging that slider re-scales
 *  existing buffers on the GPU instead of reallocating every sweep on the main thread. */
function buildSweepGeometry(
  sweep: VolumeSweep,
  bytes: Uint8Array,
  product: ProductInfo,
  valueMin: number,
  valueMax: number,
  thresholdLevel: number,
  speckle: number,
  minRangeKm: number,
  geometryMode: GeometryMode,
  pointStride: number,
): SweepGeometry {
  const rows = sweep.azimuth_deg.length;
  const cols = sweep.range_count;
  const cells = rows * cols;
  if (rows < 2 || cols < 2 || bytes.length !== cells) return { mesh: null, points: null };

  const above = new Uint8Array(cells);
  const minimumRangeM = minRangeKm * 1000;
  for (let row = 0; row < rows; row += 1) {
    for (let column = 0; column < cols; column += 1) {
      const cell = row * cols + column;
      const quantized = bytes[cell];
      const slantRangeM = sweep.range_start_m + column * sweep.range_step_m;
      above[cell] = quantized > 0 && quantized >= thresholdLevel && slantRangeM >= minimumRangeM ? 1 : 0;
    }
  }

  if (speckle > 0) {
    const floorMask = above.slice();
    for (let i = 0; i < rows; i += 1) {
      for (let j = 0; j < cols; j += 1) {
        const cell = i * cols + j;
        if (!floorMask[cell]) continue;
        let neighbours = 0;
        for (let rowOffset = -1; rowOffset <= 1; rowOffset += 1) {
          const neighbourRow = (i + rowOffset + rows) % rows;
          for (let rangeOffset = -1; rangeOffset <= 1; rangeOffset += 1) {
            if (rowOffset === 0 && rangeOffset === 0) continue;
            const neighbourRange = j + rangeOffset;
            if (neighbourRange >= 0 && neighbourRange < cols) {
              neighbours += floorMask[neighbourRow * cols + neighbourRange];
            }
          }
        }
        if (neighbours < speckle) above[cell] = 0;
      }
    }
  }

  const azimuthSin = new Float32Array(rows);
  const azimuthCos = new Float32Array(rows);
  for (let row = 0; row < rows; row += 1) {
    const azimuthRad = (sweep.azimuth_deg[row] * Math.PI) / 180;
    azimuthSin[row] = Math.sin(azimuthRad);
    azimuthCos[row] = Math.cos(azimuthRad);
  }
  // Beam coordinates depend on the range column and elevation, not azimuth. Computing
  // sqrt/asin once per column removes 359 redundant beam-model calls for every gate.
  const groundRangeKm = new Float32Array(cols);
  const heightKm = new Float32Array(cols);
  for (let column = 0; column < cols; column += 1) {
    const point = beamPoint(sweep.range_start_m + column * sweep.range_step_m, sweep.elevation_deg);
    groundRangeKm[column] = point.groundRangeM / 1000;
    heightKm[column] = point.heightM / 1000;
  }
  const palette = new Float32Array(256 * 3);
  for (let quantized = 1; quantized < 256; quantized += 1) {
    const rgb = colorFor(quantized, product, valueMin, valueMax);
    palette[quantized * 3] = rgb[0] / 255;
    palette[quantized * 3 + 1] = rgb[1] / 255;
    palette[quantized * 3 + 2] = rgb[2] / 255;
  }

  if (geometryMode === "points") {
    let pointCount = 0;
    for (let row = 0; row < rows; row += pointStride) {
      for (let column = 0; column < cols; column += pointStride) pointCount += above[row * cols + column];
    }
    if (!pointCount) return { mesh: null, points: null };
    const positions = new Float32Array(pointCount * 3);
    const colors = new Float32Array(pointCount * 3);
    const cellIndices = new Uint32Array(pointCount);
    let pointIndex = 0;
    for (let row = 0; row < rows; row += pointStride) {
      for (let column = 0; column < cols; column += pointStride) {
        const cell = row * cols + column;
        if (!above[cell]) continue;
        const target = pointIndex * 3;
        const color = bytes[cell] * 3;
        positions[target] = groundRangeKm[column] * azimuthSin[row];
        positions[target + 1] = heightKm[column];
        positions[target + 2] = groundRangeKm[column] * azimuthCos[row];
        colors[target] = palette[color];
        colors[target + 1] = palette[color + 1];
        colors[target + 2] = palette[color + 2];
        cellIndices[pointIndex] = cell;
        pointIndex += 1;
      }
    }
    return { mesh: null, points: { positions, colors, cellIndices } };
  }

  const positions = new Float32Array(cells * 3);
  const colors = new Float32Array(cells * 3);
  const cellIndices = new Uint32Array(cells);
  for (let row = 0; row < rows; row += 1) {
    for (let column = 0; column < cols; column += 1) {
      const cell = row * cols + column;
      const target = cell * 3;
      const color = bytes[cell] * 3;
      positions[target] = groundRangeKm[column] * azimuthSin[row];
      positions[target + 1] = heightKm[column];
      positions[target + 2] = groundRangeKm[column] * azimuthCos[row];
      colors[target] = palette[color];
      colors[target + 1] = palette[color + 1];
      colors[target + 2] = palette[color + 2];
      cellIndices[cell] = cell;
    }
  }

  let quadCount = 0;
  for (let row = 0; row < rows; row += 1) {
    const nextRow = (row + 1) % rows;
    for (let column = 0; column < cols - 1; column += 1) {
      const a = row * cols + column, b = a + 1, c = nextRow * cols + column, d = c + 1;
      if (above[a] && above[b] && above[c] && above[d]) quadCount += 1;
    }
  }
  if (!quadCount) return { mesh: null, points: null };
  const indices = new Uint32Array(quadCount * 6);
  let index = 0;
  for (let row = 0; row < rows; row += 1) {
    const nextRow = (row + 1) % rows;
    for (let column = 0; column < cols - 1; column += 1) {
      const a = row * cols + column, b = a + 1, c = nextRow * cols + column, d = c + 1;
      if (!(above[a] && above[b] && above[c] && above[d])) continue;
      indices[index++] = a;
      indices[index++] = c;
      indices[index++] = b;
      indices[index++] = b;
      indices[index++] = c;
      indices[index++] = d;
    }
  }
  return {
    mesh: { positions, colors, cellIndices, indices },
    points: null,
  };
}

function SweepMesh({ geometry, mode, opacity, pickContext }: { geometry: SweepGeometry; mode: DisplayMode; opacity: number; pickContext: PickContext }) {
  // Synthetic fill rings render dimmer than real sweeps, so a glance at the scene (and
  // the hover tooltip, which reads pickContext.interpolated) never confuses filled-in
  // geometry for an actual return.
  if (pickContext.interpolated) opacity *= 0.6;
  const meshGeometry = useMemo(() => {
    if (!geometry.mesh) return null;
    const geom = new THREE.BufferGeometry();
    geom.setAttribute("position", new THREE.BufferAttribute(geometry.mesh.positions, 3));
    geom.setAttribute("color", new THREE.BufferAttribute(geometry.mesh.colors, 3));
    geom.setAttribute("cellIndex", new THREE.BufferAttribute(geometry.mesh.cellIndices, 1));
    geom.setIndex(new THREE.BufferAttribute(geometry.mesh.indices, 1));
    return geom;
  }, [geometry.mesh]);

  const pointGeometry = useMemo(() => {
    if (!geometry.points) return null;
    const geom = new THREE.BufferGeometry();
    geom.setAttribute("position", new THREE.BufferAttribute(geometry.points.positions, 3));
    geom.setAttribute("color", new THREE.BufferAttribute(geometry.points.colors, 3));
    geom.setAttribute("cellIndex", new THREE.BufferAttribute(geometry.points.cellIndices, 1));
    return geom;
  }, [geometry.points]);

  useEffect(() => () => { meshGeometry?.dispose(); pointGeometry?.dispose(); }, [meshGeometry, pointGeometry]);
  // Synthetic surfaces are visual context, not measured cuts. Excluding them from pointer
  // picking also prevents every mouse move from raycasting through all fill triangles.
  const raycast = pickContext.interpolated ? SKIP_RAYCAST : undefined;

  if (mode === "points") {
    if (!pointGeometry) return null;
    return (
      <points geometry={pointGeometry} renderOrder={1} userData={{ pickContext }} raycast={raycast}>
        <pointsMaterial vertexColors size={1.3} sizeAttenuation transparent opacity={opacity} depthWrite />
      </points>
    );
  }
  if (!meshGeometry) return null;
  // depthWrite stays on even though the material is transparent: each sweep is a
  // separate large mesh, and three.js only sorts transparent draws back-to-front by
  // whole-object centroid, not per-fragment. Without depth writes, two sweeps that are
  // genuinely tens of km apart in height blend by draw order instead of true depth,
  // which is what made distant wireframes appear fused into the near scan.
  return (
    <mesh geometry={meshGeometry} renderOrder={1} userData={{ pickContext }} raycast={raycast}>
      <meshBasicMaterial vertexColors transparent opacity={opacity} side={THREE.DoubleSide} depthWrite wireframe={mode === "wireframe"} />
    </mesh>
  );
}

/** Each keyed layer owns its geometry memo. Selecting one more real sweep therefore builds
 * only that layer; existing visible layers keep their CPU buffers instead of all being
 * regenerated by one parent-level array memo. */
const PreparedSweepMesh = memo(function PreparedSweepMesh({ entry, mode, opacity, product, valueMin, valueMax, thresholdLevel, speckle, minRangeKm, pointStride }: {
  entry: VolumeSweepData;
  mode: DisplayMode;
  opacity: number;
  product: ProductInfo;
  valueMin: number;
  valueMax: number;
  thresholdLevel: number;
  speckle: number;
  minRangeKm: number;
  pointStride: number;
}) {
  const geometryMode: GeometryMode = mode === "points" ? "points" : "mesh";
  const geometry = useMemo(
    () => buildSweepGeometry(entry.sweep, entry.bytes, product, valueMin, valueMax, thresholdLevel, speckle, minRangeKm, geometryMode, pointStride),
    [entry.sweep, entry.bytes, product, valueMin, valueMax, thresholdLevel, speckle, minRangeKm, geometryMode, pointStride],
  );
  return <SweepMesh geometry={geometry} mode={mode} opacity={opacity} pickContext={entry} />;
});

function RangeRing({ radiusKm, unitSystem }: { radiusKm: number; unitSystem: UnitSystem }) {
  const geometry = useMemo(() => {
    const segments = 128;
    const points = new Float32Array((segments + 1) * 3);
    for (let i = 0; i <= segments; i += 1) {
      const angle = (i / segments) * Math.PI * 2;
      points[i * 3] = radiusKm * Math.sin(angle);
      points[i * 3 + 1] = 0;
      points[i * 3 + 2] = radiusKm * Math.cos(angle);
    }
    const geom = new THREE.BufferGeometry();
    geom.setAttribute("position", new THREE.BufferAttribute(points, 3));
    return geom;
  }, [radiusKm]);

  return (
    <group>
      <lineLoop geometry={geometry} renderOrder={-1}>
        <lineBasicMaterial color="#3d4551" transparent opacity={0.7} depthWrite={false} />
      </lineLoop>
      <Html position={[0, 0, radiusKm]} transform={false} occlude={false} className="volume-ring-label">
        {formatDistance(radiusKm * 1000, unitSystem)}
      </Html>
    </group>
  );
}

/** N/S/E/W markers at the edge of the ground reference, in the same ENU frame as
 *  everything else here: bearing 0° (north) is +Z, 90° (east) is +X (see
 *  `groundRangeAndBearing`), so the labels are just that convention spelled out at the
 *  four cardinal bearings. */
function CompassRose({ radiusKm }: { radiusKm: number }) {
  const points: [string, number, number][] = [
    ["N", 0, radiusKm],
    ["S", 0, -radiusKm],
    ["E", radiusKm, 0],
    ["W", -radiusKm, 0],
  ];
  return (
    <group>
      {points.map(([label, x, z]) => (
        <Html key={label} position={[x, 0, z]} transform={false} occlude={false} className="volume-compass-label">
          {label}
        </Html>
      ))}
    </group>
  );
}

/** State outlines and range rings, projected into the same local ENU frame as the sweep
 *  meshes so they line up under the echoes with no separate coordinate system to drift. */
function GroundReference({ station, maxRangeKm, unitSystem }: { station: Station; maxRangeKm: number; unitSystem: UnitSystem }) {
  const [segments, setSegments] = useState<Float32Array | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetch("/us-states.json")
      .then((response) => response.json())
      .then((geojson: { features: { geometry: { type: string; coordinates: unknown } }[] }) => {
        if (cancelled) return;
        const points: number[] = [];
        for (const feature of geojson.features) {
          const rings: [number, number][][] = feature.geometry.type === "Polygon"
            ? (feature.geometry.coordinates as [number, number][][])
            : (feature.geometry.coordinates as [number, number][][][]).flat();
          for (const ring of rings) {
            let previous: [number, number] | null = null;
            for (const [lon, lat] of ring) {
              const { rangeM, bearingDeg } = groundRangeAndBearing(station.latitude, station.longitude, lat, lon);
              if (rangeM > maxRangeKm * 1000) { previous = null; continue; }
              const bearingRad = (bearingDeg * Math.PI) / 180;
              const point: [number, number] = [(rangeM * Math.sin(bearingRad)) / 1000, (rangeM * Math.cos(bearingRad)) / 1000];
              if (previous) points.push(previous[0], 0, previous[1], point[0], 0, point[1]);
              previous = point;
            }
          }
        }
        setSegments(new Float32Array(points));
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [station.latitude, station.longitude, maxRangeKm]);

  const geometry = useMemo(() => {
    if (!segments || !segments.length) return null;
    const geom = new THREE.BufferGeometry();
    geom.setAttribute("position", new THREE.BufferAttribute(segments, 3));
    return geom;
  }, [segments]);

  const rings = [50, 100, 150, 200].filter((km) => km <= maxRangeKm * 1.25);

  return (
    <group>
      {geometry && (
        <lineSegments geometry={geometry} renderOrder={-1}>
          <lineBasicMaterial color="#565c65" transparent opacity={0.85} depthWrite={false} />
        </lineSegments>
      )}
      {rings.map((km) => <RangeRing key={km} radiusKm={km} unitSystem={unitSystem} />)}
      <CompassRose radiusKm={maxRangeKm * 1.08} />
      <mesh>
        <sphereGeometry args={[0.6, 16, 16]} />
        <meshBasicMaterial color="#58b4ff" />
      </mesh>
    </group>
  );
}

const VIEW_PRESETS = [
  { view: "front", label: "Front", key: "1" },
  { view: "right", label: "Right", key: "3" },
  { view: "top", label: "Top", key: "7" },
] as const;

type ViewportApi = { setView: (name: "front" | "back" | "left" | "right" | "top" | "bottom") => void; toggleOrthographic: () => void; frame: () => void; frameAll: () => void };

/** Bridges Blender-style keyboard/gizmo navigation into the r3f tree: preset views, the
 *  perspective/orthographic toggle, and framing all animate the camera rather than cut,
 *  and report the active view name back up to the plain-HTML overlay label. Reads the
 *  live default camera from the r3f store rather than owning one itself — the actual
 *  perspective/orthographic cameras are drei's own `makeDefault` components, which are
 *  the tested way to swap r3f's default camera and avoids fighting r3f's own
 *  auto-created default camera on the first frame. */
function ViewportController({ apiRef, maxRangeKm, orthographicRef: sharedOrthographicRef, onToggleOrthographic, onViewLabel }: {
  apiRef: MutableRefObject<ViewportApi | null>;
  maxRangeKm: number;
  orthographicRef: MutableRefObject<boolean>;
  onToggleOrthographic: () => void;
  onViewLabel: (label: string) => void;
}) {
  const { camera, invalidate } = useThree();
  const controls = useThree((state) => state.controls) as unknown as { target: THREE.Vector3; update: () => void } | null;
  const lastViewRef = useRef("Free");
  const animRef = useRef<{ fromPos: THREE.Vector3; toPos: THREE.Vector3; fromTarget: THREE.Vector3; toTarget: THREE.Vector3; start: number; duration: number } | null>(null);
  const distance = Math.max(maxRangeKm * 1.6, 20);

  useFrame(() => {
    const anim = animRef.current;
    if (!anim) return;
    const now = performance.now();
    const t = Math.min(1, (now - anim.start) / anim.duration);
    const eased = 1 - (1 - t) ** 3;
    camera.position.lerpVectors(anim.fromPos, anim.toPos, eased);
    if (controls) {
      controls.target.lerpVectors(anim.fromTarget, anim.toTarget, eased);
      controls.update();
    }
    if (t >= 1) animRef.current = null;
    else invalidate();
  });

  useEffect(() => {
    function reportLabel() {
      onViewLabel(`${lastViewRef.current} · ${sharedOrthographicRef.current ? "Orthographic" : "Perspective"}`);
    }
    function animateTo(position: THREE.Vector3, target: THREE.Vector3) {
      animRef.current = {
        fromPos: camera.position.clone(), toPos: position,
        fromTarget: controls ? controls.target.clone() : new THREE.Vector3(),
        toTarget: target, start: performance.now(), duration: 450,
      };
      invalidate();
    }
    const presets: Record<string, THREE.Vector3> = {
      front: new THREE.Vector3(0, 0, distance),
      back: new THREE.Vector3(0, 0, -distance),
      right: new THREE.Vector3(distance, 0, 0),
      left: new THREE.Vector3(-distance, 0, 0),
      top: new THREE.Vector3(0, distance, 0.001),
      bottom: new THREE.Vector3(0, -distance, 0.001),
    };
    const labels: Record<string, string> = { front: "Front", back: "Back", right: "Right", left: "Left", top: "Top", bottom: "Bottom" };

    apiRef.current = {
      setView(name) {
        animateTo(presets[name], new THREE.Vector3(0, 0, 0));
        lastViewRef.current = labels[name];
        reportLabel();
      },
      toggleOrthographic() {
        onToggleOrthographic();
        reportLabel();
      },
      frame() {
        const direction = camera.position.clone().sub(controls?.target ?? new THREE.Vector3()).normalize();
        animateTo(direction.multiplyScalar(distance), new THREE.Vector3(0, 0, 0));
      },
      // The scene contains only the volume and its ground reference, so framing
      // "everything" and framing "the volume" land on the same shot.
      frameAll() {
        const direction = camera.position.clone().sub(controls?.target ?? new THREE.Vector3()).normalize();
        animateTo(direction.multiplyScalar(distance * 1.15), new THREE.Vector3(0, 0, 0));
      },
    };
    reportLabel();
  }, [apiRef, camera, controls, distance, invalidate, onToggleOrthographic, onViewLabel, sharedOrthographicRef]);

  return null;
}

export default function RadarVolume3D({ metadata, buffer, displayMode, exaggeration, floorValue, speckle, minRangeKm, opacity, visibleSweeps, unitSystem, fillGaps, onFirstFrame }: {
  metadata: VolumeMetadata;
  buffer: ArrayBuffer;
  displayMode: DisplayMode;
  exaggeration: number;
  floorValue: number;
  speckle: number;
  minRangeKm: number;
  opacity: number;
  visibleSweeps: Record<string, boolean>;
  unitSystem: UnitSystem;
  fillGaps: boolean;
  onFirstFrame?: () => void;
}) {
  const [lowPower] = useLowPower();
  const apiRef = useRef<ViewportApi | null>(null);
  const [viewLabel, setViewLabel] = useState("Free · Perspective");
  const [orthographic, setOrthographic] = useState(false);
  const orthographicRef = useRef(false);
  const perspectiveRef = useRef<THREE.PerspectiveCamera>(null);
  const orthoRef = useRef<THREE.OrthographicCamera>(null);
  const gridRef = useRef<THREE.Mesh>(null);
  const draggingRef = useRef(false);
  const pendingMove = useRef<{ x: number; y: number; intersection: THREE.Intersection; pickContext: PickContext } | null>(null);
  const frameRequested = useRef(false);
  const [tooltip, setTooltip] = useState<Tooltip | null>(null);
  const [webglLost, setWebglLost] = useState(false);
  const [webglRetry, setWebglRetry] = useState(0);

  const maxRangeKm = useMemo(
    () => Math.max(...metadata.sweeps.map((sweep) => (sweep.range_start_m + sweep.range_step_m * (sweep.range_count - 1)) / 1000), 20),
    [metadata.sweeps],
  );
  const distance = Math.max(maxRangeKm * 1.6, 20);
  const thresholdLevel = Math.round(((floorValue - metadata.value_min) / (metadata.value_max - metadata.value_min)) * 254) + 1;

  useEffect(() => {
    if (!gridRef.current) return;
    const materials = Array.isArray(gridRef.current.material) ? gridRef.current.material : [gridRef.current.material];
    for (const material of materials) material.depthWrite = false;
  }, []);

  function toggleOrthographic() {
    // Copy the outgoing camera's pose onto the incoming one first, so the swap holds the
    // same shot instead of snapping back to each camera's own initial position.
    const from = orthographicRef.current ? orthoRef.current : perspectiveRef.current;
    const to = orthographicRef.current ? perspectiveRef.current : orthoRef.current;
    if (from && to) {
      to.position.copy(from.position);
      to.quaternion.copy(from.quaternion);
    }
    orthographicRef.current = !orthographicRef.current;
    setOrthographic(orthographicRef.current);
  }

  const sourceSweeps = useMemo<VolumeSweepData[]>(
    () => metadata.sweeps.map((sweep) => ({
      sweep,
      bytes: new Uint8Array(buffer, sweep.offset, sweep.length),
      interpolated: false,
    })),
    [metadata.sweeps, buffer],
  );
  const visibleSweepData = useMemo(
    () => sourceSweeps
      .filter((entry) => visibleSweeps[entry.sweep.id] !== false)
      .sort((a, b) => a.sweep.elevation_deg - b.sweep.elevation_deg),
    [sourceSweeps, visibleSweeps],
  );
  const interpolatedSweeps = useMemo(
    () => fillGaps ? buildInterpolatedSweeps(visibleSweepData) : [],
    [fillGaps, visibleSweepData],
  );
  const renderedSweeps = useMemo(
    () => [...visibleSweepData, ...interpolatedSweeps].sort((a, b) => a.sweep.elevation_deg - b.sweep.elevation_deg),
    [visibleSweepData, interpolatedSweeps],
  );
  const pointStride = useMemo(() => {
    if (displayMode !== "points") return 1;
    let stride = 1;
    while (renderedSweeps.reduce((total, entry) => (
      total
      + Math.ceil(entry.sweep.azimuth_deg.length / stride)
        * Math.ceil(entry.sweep.range_count / stride)
    ), 0) > MAX_RENDERED_POINTS) stride += 1;
    return stride;
  }, [displayMode, renderedSweeps]);

  useEffect(() => {
    pendingMove.current = null;
    setTooltip(null);
  }, [metadata, buffer, displayMode, renderedSweeps, thresholdLevel, speckle, minRangeKm]);

  function clearTooltip() {
    pendingMove.current = null;
    setTooltip(null);
  }

  function cellFromIntersection(intersection: THREE.Intersection): number | null {
    const object = intersection.object;
    if (!(object instanceof THREE.Mesh || object instanceof THREE.Points)) return null;
    const geometry = object.geometry;
    const cells = geometry.getAttribute("cellIndex");
    if (!cells) return null;
    if (object instanceof THREE.Points) {
      return intersection.index == null ? null : Math.round(cells.getX(intersection.index));
    }
    if (intersection.faceIndex == null || !geometry.index) return null;

    let closestCell: number | null = null;
    let closestDistance = Infinity;
    const vertex = new THREE.Vector3();
    const position = geometry.getAttribute("position");
    for (let corner = 0; corner < 3; corner += 1) {
      const vertexIndex = geometry.index.getX(intersection.faceIndex * 3 + corner);
      vertex.fromBufferAttribute(position, vertexIndex);
      object.localToWorld(vertex);
      const distanceToHit = vertex.distanceToSquared(intersection.point);
      if (distanceToHit < closestDistance) {
        closestDistance = distanceToHit;
        closestCell = Math.round(cells.getX(vertexIndex));
      }
    }
    return closestCell;
  }

  function queueTooltip(intersection: THREE.Intersection, x: number, y: number) {
    if (draggingRef.current) return;
    const pickContext = (intersection.object.userData as { pickContext?: PickContext }).pickContext;
    if (!pickContext) return;
    pendingMove.current = { x, y, intersection, pickContext };
    if (frameRequested.current) return;
    frameRequested.current = true;
    requestAnimationFrame(() => {
      frameRequested.current = false;
      const move = pendingMove.current;
      if (!move || draggingRef.current) { setTooltip(null); return; }
      const cellIndex = cellFromIntersection(move.intersection);
      if (cellIndex == null) { setTooltip(null); return; }
      const { sweep, bytes, interpolated } = move.pickContext;
      const rangeGate = cellIndex % sweep.range_count;
      const azimuthIndex = Math.floor(cellIndex / sweep.range_count);
      const rangeM = sweep.range_start_m + rangeGate * sweep.range_step_m;
      const { heightM } = beamPoint(rangeM, sweep.elevation_deg);
      const quantized = bytes[cellIndex];
      setTooltip({
        x: move.x,
        y: move.y,
        rangeM,
        azimuthDeg: sweep.azimuth_deg[azimuthIndex],
        beamAglM: heightM,
        beamMslM: metadata.altitude_m != null ? heightM + metadata.altitude_m : null,
        productValue: valueForQuantized(quantized, metadata.value_min, metadata.value_max),
        interpolated: interpolated ?? false,
      });
    });
  }

  function onKeyDown(event: React.KeyboardEvent<HTMLDivElement>) {
    const api = apiRef.current;
    if (!api) return;
    switch (event.key) {
      case "1": api.setView(event.ctrlKey ? "back" : "front"); break;
      case "3": api.setView(event.ctrlKey ? "left" : "right"); break;
      case "7": api.setView(event.ctrlKey ? "bottom" : "top"); break;
      case "5": api.toggleOrthographic(); break;
      case ".": api.frame(); break;
      case "Home": api.frameAll(); break;
      default: return;
    }
    event.preventDefault();
  }

  if (webglLost) return (
    <div className="volume-viewport volume-fallback" role="alert">
      <p>WebGL context lost.</p>
      <button type="button" className="usa-button" onClick={() => { setWebglLost(false); setWebglRetry((value) => value + 1); }}>Retry</button>
    </div>
  );

  return (
    <div className="volume-viewport" tabIndex={0} onKeyDown={onKeyDown} onPointerLeave={clearTooltip} aria-label="3D radar volume viewport">
      <Canvas key={`${webglRetry}-${lowPower}`} frameloop="demand" dpr={lowPower ? 1 : [1, 1.5]} gl={{ antialias: !lowPower, powerPreference: lowPower ? "low-power" : "high-performance" }} onCreated={({ gl }) => {
        gl.domElement.addEventListener("webglcontextlost", (event) => { event.preventDefault(); setWebglLost(true); }, { once: true });
      }}>
        <FirstFrame onRendered={onFirstFrame} />
        <color attach="background" args={["#1b1b1b"]} />
        <PerspectiveCamera
          ref={perspectiveRef}
          makeDefault={!orthographic}
          position={[distance * 0.6, distance * 0.5, distance * 0.6]}
          fov={45}
          near={0.1}
          far={distance * 40}
        />
        <OrthographicCamera
          ref={orthoRef}
          makeDefault={orthographic}
          position={[distance * 0.6, distance * 0.5, distance * 0.6]}
          left={-distance}
          right={distance}
          top={distance}
          bottom={-distance}
          zoom={1}
          near={0.1}
          far={distance * 40}
        />
        <ViewportController apiRef={apiRef} maxRangeKm={maxRangeKm} orthographicRef={orthographicRef} onToggleOrthographic={toggleOrthographic} onViewLabel={setViewLabel} />
        <OrbitControls
          makeDefault
          enableDamping
          dampingFactor={0.08}
          screenSpacePanning
          target={[0, 0, 0]}
          mouseButtons={{ LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.ROTATE, RIGHT: THREE.MOUSE.PAN }}
          onStart={() => { draggingRef.current = true; clearTooltip(); }}
          onEnd={() => { draggingRef.current = false; }}
        />
        <MiddleButtonModifiers />
        <Grid ref={gridRef} renderOrder={-2} position={[0, -0.01, 0]} args={[maxRangeKm * 2.4, maxRangeKm * 2.4]} cellSize={10} cellColor="#3d4551" sectionSize={50} sectionColor="#565c65" fadeDistance={maxRangeKm * 3} infiniteGrid />
        <GroundReference station={metadata.station} maxRangeKm={maxRangeKm} unitSystem={unitSystem} />
        {/* Vertical exaggeration lives here rather than in the vertex data, so the slider
            is a transform update rather than a full geometry rebuild every drag frame.
            Chrome is ordered explicitly under radar data on each drawn object because
            renderOrder does not inherit through this group. */}
        <group scale={[1, exaggeration, 1]}>
          <group
            onPointerMove={(event) => {
              const intersection = event.intersections.find((hit) => (hit.object.userData as { pickContext?: PickContext }).pickContext);
              if (!intersection) { clearTooltip(); return; }
              event.stopPropagation();
              queueTooltip(intersection, event.clientX, event.clientY);
            }}
            onPointerOut={clearTooltip}
          >
            {renderedSweeps.map((entry) => (
              <PreparedSweepMesh
                key={entry.sweep.id}
                entry={entry}
                mode={displayMode}
                opacity={opacity}
                product={metadata.product}
                valueMin={metadata.value_min}
                valueMax={metadata.value_max}
                thresholdLevel={thresholdLevel}
                speckle={speckle}
                minRangeKm={minRangeKm}
                pointStride={pointStride}
              />
            ))}
          </group>
        </group>
        <GizmoHelper alignment="top-right" margin={[64, 112]}>
          <CompassGizmo />
        </GizmoHelper>
      </Canvas>
      <p className="volume-view-label">{viewLabel}</p>
      {/* The keyboard presets, made visible: each button names its key, so the shortcuts are
          discoverable without documentation. */}
      <div className="volume-view-presets" role="toolbar" aria-label="View">
        {VIEW_PRESETS.map((preset) => (
          <button key={preset.view} type="button" className="usa-button usa-button--outline usa-button--inverse" aria-keyshortcuts={preset.key}
            onClick={() => apiRef.current?.setView(preset.view)}>{preset.label}<kbd aria-hidden="true">{preset.key}</kbd></button>
        ))}
        <button type="button" className="usa-button usa-button--outline usa-button--inverse" aria-pressed={orthographic} aria-keyshortcuts="5"
          onClick={() => apiRef.current?.toggleOrthographic()}>Ortho<kbd aria-hidden="true">5</kbd></button>
        <button type="button" className="usa-button usa-button--outline usa-button--inverse" aria-keyshortcuts="Home"
          onClick={() => apiRef.current?.frameAll()}>Frame all<kbd aria-hidden="true">Home</kbd></button>
      </div>
      {tooltip && (
        <div
          className="cursor-tooltip"
          aria-hidden="true"
          style={{ left: tooltip.x, top: tooltip.y, transform: `translate(${tooltip.x > window.innerWidth - 200 ? "calc(-100% - 14px)" : "14px"}, ${tooltip.y > window.innerHeight - 200 ? "calc(-100% - 14px)" : "14px"})` }}
        >
          <div><span>Range</span><span>{formatDistance(tooltip.rangeM, unitSystem)}</span></div>
          <div><span>Azimuth</span><span>{Math.round(tooltip.azimuthDeg)}°</span></div>
          {/* Beam heights stay in whole meters because small AGL changes are harder to compare in km/ft. */}
          <div><span>Altitude AGL</span><span>{Math.round(tooltip.beamAglM).toLocaleString()} m</span></div>
          <div><span>Altitude MSL</span><span>{tooltip.beamMslM == null ? "—" : `${Math.round(tooltip.beamMslM).toLocaleString()} m`}</span></div>
          <div><span>{metadata.product.label}</span><span>{tooltip.productValue.toFixed(1)} {metadata.product.unit}</span></div>
          {tooltip.interpolated && <div><span>Source</span><span>Interpolated</span></div>}
        </div>
      )}
    </div>
  );
}

/** Shift/Ctrl re-map the middle button live (Shift -> pan, Ctrl -> dolly, otherwise
 *  orbit), since three's OrbitControls only maps one action per button and cannot
 *  branch on a modifier key by itself. */
function MiddleButtonModifiers() {
  const controls = useThree((state) => state.controls) as unknown as { mouseButtons: { LEFT: THREE.MOUSE; MIDDLE: THREE.MOUSE; RIGHT: THREE.MOUSE } } | null;

  useEffect(() => {
    function sync(event: KeyboardEvent) {
      if (!controls) return;
      controls.mouseButtons.MIDDLE = event.ctrlKey || event.metaKey ? THREE.MOUSE.DOLLY : event.shiftKey ? THREE.MOUSE.PAN : THREE.MOUSE.ROTATE;
    }
    window.addEventListener("keydown", sync);
    window.addEventListener("keyup", sync);
    return () => {
      window.removeEventListener("keydown", sync);
      window.removeEventListener("keyup", sync);
    };
  }, [controls]);

  return null;
}
