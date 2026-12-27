// esbuild embeds the CSS in the single HA resource. Each shadow root gets
// the common tokens and only the component rules that it needs.
import shared from "./styles/shared.css";
import chart from "./styles/chart.css";
import forecast from "./styles/forecast.css";
import consumption from "./styles/consumption.css";
import cascade from "./styles/cascade.css";
import appliances from "./styles/appliances.css";
import quality from "./styles/quality.css";
import gridCharge from "./styles/grid-charge.css";

const style = (...rules) =>
  `<style>${[...rules, shared, quality].join("\n")}</style>`;
export const forecast_card_style_0 = style(
  "ha-card {padding: 12px 16px}",
  gridCharge,
);
export const consumption_card_style_0 = style("ha-card {padding: 12px 16px}");
export const forecast_card_style_1 = style(chart, forecast, gridCharge);
export const consumption_card_style_1 = style(chart, consumption);
export const cascade_card_style_0 = style(cascade, gridCharge);
export const applianceStyle = style(appliances);
