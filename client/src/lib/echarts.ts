// Modular ECharts: register only what Lego draws (bar, line, pie, heatmap +
// grid/tooltip/legend/visualMap on canvas). Roughly a third of the full
// library's size, so chart pages load much faster.
import * as echarts from 'echarts/core';
import { BarChart, HeatmapChart, LineChart, PieChart } from 'echarts/charts';
import { GridComponent, LegendComponent, TooltipComponent, VisualMapComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';

echarts.use([BarChart, LineChart, PieChart, HeatmapChart, GridComponent, TooltipComponent, LegendComponent,
  VisualMapComponent, CanvasRenderer]);

export default echarts;
export type { ECharts, EChartsCoreOption as EChartsOption } from 'echarts/core';
