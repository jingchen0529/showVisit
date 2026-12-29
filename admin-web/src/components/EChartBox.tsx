import { useEffect, useRef } from 'react';
import * as echarts from 'echarts';
import type { EChartsOption } from 'echarts';
import { useUiStore } from '@/stores/uiStore';

interface EChartBoxProps {
  option: EChartsOption;
  height?: number;
}

export function EChartBox({ option, height = 280 }: EChartBoxProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);
  const themeMode = useUiStore((s) => s.themeMode);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const instance = echarts.init(el, themeMode === 'dark' ? 'dark' : undefined);
    chartRef.current = instance;
    instance.setOption({ backgroundColor: 'transparent', ...option }, true);

    const observer = new ResizeObserver(() => {
      instance.resize();
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
      instance.dispose();
      chartRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [themeMode]);

  useEffect(() => {
    if (chartRef.current) {
      chartRef.current.setOption({ backgroundColor: 'transparent', ...option }, true);
    }
  }, [option]);

  return <div ref={containerRef} style={{ width: '100%', height }} />;
}
