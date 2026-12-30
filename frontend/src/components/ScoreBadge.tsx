/**
 * 评测分数徽章（DeepEval 语法）：score (+ threshold) + pass/fail 徽章。
 * threshold 缺失时只显示分数，不虚构通过判定。
 */

import { Tag, Typography, theme } from 'antd'

interface Props {
  score: number | undefined | null
  threshold?: number | null
  /** 显式通过判定；缺省时若有 threshold 用 score >= threshold 推断 */
  passed?: boolean | null
  metric?: string
}

export default function ScoreBadge({ score, threshold, passed, metric }: Props) {
  const {
    token: { colorSuccessBg, colorSuccess, colorErrorBg, colorError },
  } = theme.useToken()

  if (score === undefined || score === null || Number.isNaN(score)) {
    return <Typography.Text type="secondary">—</Typography.Text>
  }

  const isPass = passed ?? (threshold !== undefined && threshold !== null ? score >= threshold : null)
  const passStyle =
    isPass === true
      ? { background: colorSuccessBg, color: colorSuccess, borderColor: colorSuccess }
      : isPass === false
        ? { background: colorErrorBg, color: colorError, borderColor: colorError }
        : undefined

  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
      {metric && (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {metric}
        </Typography.Text>
      )}
      <Tag style={passStyle} bordered={isPass !== null}>
        {score.toFixed(3)}
        {threshold !== undefined && threshold !== null && (
          <span style={{ opacity: 0.7, marginLeft: 4 }}>/ {threshold}</span>
        )}
      </Tag>
    </span>
  )
}
