"use client";

import {useEffect, useId, useState} from "react";

type DiagramSize = {width: number; height: number};

function cleanupMermaidNodes(id: string) {
  document.getElementById(id)?.remove();
  document.getElementById(`d${id}`)?.remove();
}

function escapeLabel(value: string) {
  return value.replace(/\\/g, "\\\\").replace(/"/g, "\\\"");
}

export function normalizeMermaidChart(source: string) {
  let subgraphIndex = 0;
  return source
    .replace(/[“”]/g, "\"")
    .replace(/[‘’]/g, "'")
    .split(/\r?\n/)
    .map(line => {
      const quotedSubgraph = line.match(/^(\s*)subgraph\s+['"]([^'"]+)['"]\s*$/);
      if (quotedSubgraph) {
        subgraphIndex += 1;
        return `${quotedSubgraph[1]}subgraph group_${subgraphIndex}["${escapeLabel(quotedSubgraph[2])}"]`;
      }
      return line.replace(
        /\b([A-Za-z][A-Za-z0-9_]*)\['([^'\r\n]*)'\]/g,
        (_, id: string, label: string) => `${id}["${escapeLabel(label)}"]`,
      );
    })
    .join("\n")
    .trim();
}

function prepareSvgForExport(source: string, size: DiagramSize) {
  const parsed = new DOMParser().parseFromString(source, "image/svg+xml");
  const root = parsed.documentElement;
  root.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  root.setAttribute("width", String(size.width));
  root.setAttribute("height", String(size.height));
  root.querySelectorAll("style").forEach(style => {
    style.textContent = (style.textContent || "")
      .replace(/@import[^;]+;/gi, "")
      .replace(/url\(\s*(['"]?)(?:https?:|blob:)[^)]+\)/gi, "none");
  });
  root.querySelectorAll("image").forEach(image => {
    const href = image.getAttribute("href") || image.getAttribute("xlink:href") || "";
    if (/^(?:https?:|blob:)/i.test(href)) image.remove();
  });
  return new XMLSerializer().serializeToString(root);
}

function svgDataUrl(source: string) {
  const bytes = new TextEncoder().encode(source);
  let binary = "";
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return `data:image/svg+xml;base64,${btoa(binary)}`;
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function MermaidDiagram({chart}: {chart: string}) {
  const reactId = useId();
  const [svg, setSvg] = useState("");
  const [error, setError] = useState("");
  const [exportMessage, setExportMessage] = useState("");
  const [scale, setScale] = useState(1);
  const [size, setSize] = useState<DiagramSize>({width: 960, height: 540});

  useEffect(() => {
    let active = true;
    const id = `mermaid-${reactId.replace(/[^a-zA-Z0-9_-]/g, "")}-${Math.random().toString(36).slice(2)}`;
    const normalizedChart = normalizeMermaidChart(chart);
    setSvg(""); setError(""); setExportMessage("");
    void import("mermaid").then(async module => {
      module.default.initialize({
        startOnLoad: false, securityLevel: "strict", theme: "dark",
        flowchart: {htmlLabels: false, curve: "basis"},
      });
      const valid = await module.default.parse(normalizedChart, {suppressErrors: true});
      if (!valid) throw new Error("Mermaid 语法未通过校验");
      if (!active) return;
      const rendered = await module.default.render(id, normalizedChart);
      cleanupMermaidNodes(id);
      if (active) {
        const parsed = new DOMParser().parseFromString(rendered.svg, "image/svg+xml");
        const element = parsed.documentElement;
        const viewBox = (element.getAttribute("viewBox") || "").split(/\s+/).map(Number);
        const width = viewBox.length === 4 ? viewBox[2] : Number(element.getAttribute("width"));
        const height = viewBox.length === 4 ? viewBox[3] : Number(element.getAttribute("height"));
        setSize({
          width: Number.isFinite(width) && width > 0 ? width : 960,
          height: Number.isFinite(height) && height > 0 ? height : 540,
        });
        setScale(1); setSvg(rendered.svg);
      }
    }).catch(reason => {
      cleanupMermaidNodes(id);
      if (active) setError(reason instanceof Error ? reason.message : "图表渲染失败");
    });
    return () => { active = false; cleanupMermaidNodes(id); };
  }, [chart, reactId]);

  if (error) return <div className="mermaid-error"><strong>架构图无法渲染</strong><span>{error}</span><details><summary>查看 Mermaid 源码</summary><pre>{chart}</pre></details></div>;
  if (!svg) return <div className="mermaid-loading">正在绘制架构图…</div>;

  function exportSvg() {
    setExportMessage("");
    downloadBlob(new Blob([prepareSvgForExport(svg, size)], {type: "image/svg+xml;charset=utf-8"}), "stellawiki-diagram.svg");
    setExportMessage("SVG 已导出");
  }

  function exportPng() {
    setExportMessage("正在生成 PNG…");
    const image = new Image();
    image.onload = () => {
      try {
        const ratio = 2;
        const canvas = document.createElement("canvas");
        canvas.width = Math.ceil(size.width * ratio);
        canvas.height = Math.ceil(size.height * ratio);
        const context = canvas.getContext("2d");
        if (!context) throw new Error("浏览器无法创建画布");
        context.scale(ratio, ratio);
        context.fillStyle = "#0d111e";
        context.fillRect(0, 0, size.width, size.height);
        context.drawImage(image, 0, 0, size.width, size.height);
        canvas.toBlob(blob => {
          if (!blob) { setExportMessage("PNG 生成失败"); return; }
          downloadBlob(blob, "stellawiki-diagram.png");
          setExportMessage("PNG 已导出");
        }, "image/png");
      } catch (reason) {
        setExportMessage(reason instanceof Error ? `PNG 导出失败：${reason.message}` : "PNG 导出失败");
      }
    };
    image.onerror = () => setExportMessage("PNG 导出失败：SVG 无法载入");
    image.src = svgDataUrl(prepareSvgForExport(svg, size));
  }

  return <figure className="mermaid-diagram">
    <figcaption className="mermaid-toolbar">
      <div><button type="button" onClick={() => setScale(value => Math.max(.5, value - .25))} aria-label="缩小架构图">−</button><button type="button" onClick={() => setScale(1)} aria-label="重置架构图缩放">{Math.round(scale * 100)}%</button><button type="button" onClick={() => setScale(value => Math.min(3, value + .25))} aria-label="放大架构图">＋</button></div>
      <div><span className="mermaid-export-status" aria-live="polite">{exportMessage}</span><button type="button" onClick={exportSvg}>导出 SVG</button><button type="button" onClick={exportPng}>导出 PNG</button></div>
    </figcaption>
    <div className="mermaid-viewport">
      <div className="mermaid-canvas" style={{width: size.width * scale, height: size.height * scale}}>
        <div style={{width: size.width, height: size.height, transform: `scale(${scale})`}} dangerouslySetInnerHTML={{__html: svg}}/>
      </div>
    </div>
  </figure>;
}
