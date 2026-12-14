---
name: "A案チーム インジケーター"
description: "TradingView風のライトテーマを基調とした、日本株トレード手法（B5・一目・残差）の候補一覧と日足チャート分析のための高密度・高視認性デザインシステム。"
---

## Overview

**A案チーム インジケーター**は、日本株のスイングトレード戦略（B5・一目・残差）におけるシグナル候補のスクリーニングと、個別銘柄のテクニカル分析を迷いなく行うためのプロフェッショナル・トレーディングUIです。

デザインスタイルは **Corporate / Modern（TradingView風ライト・ターミナル）** を採用しています。純白（`#FFFFFF`）のキャンバスと極細のグレー罫線（`#E0E3EB`）によって情報の境界を静かに整理し、プラス（緑）・マイナス（赤）・手法バッジ（B5=赤 / 一目=青 / 残差=緑）のセマンティックカラーが瞬時に視線を引きつける設計です。装飾的な影やグラデーションを排し、数値の比較・意思決定のスピードと正確さを最優先します。

## Colors

純白のサーフェスを基準に、TradingView準拠の視認性の高い金融カラーを採用しています。プラス・利確・残差にはティールグリーン（`#089981`）、マイナス・損切・B5にはクリムゾンレッド（`#F23645`）、一目均衡表にはロイヤルブルー（`#2962FF`）を割り当て、色だけで判断させないよう必ずラベルや符号（`+`/`-`）・アイコンと併用します。

```yaml
colors:
  positive: "#067D6A"
  on-positive: "#FFFFFF"
  positive-container: "#E6F5F2"
  on-positive-container: "#055C4D"
  negative: "#D92638"
  on-negative: "#FFFFFF"
  negative-container: "#FEECEE"
  on-negative-container: "#9E1420"
  ichimoku: "#2962FF"
  on-ichimoku: "#FFFFFF"
  ichimoku-container: "#EBF1FF"
  on-ichimoku-container: "#0039B5"
  warning: "#D97706"
  on-warning: "#2A2A2A"
  warning-container: "#FEF3C7"
  on-warning-container: "#78350F"
  light:
    primary: "#003CBC"
    on-primary: "#FFFFFF"
    primary-container: "#1E53E5"
    on-primary-container: "#D6DCFF"
    secondary: "#4B5B99"
    on-secondary: "#FFFFFF"
    secondary-container: "#E8ECF5"
    on-secondary-container: "#191B24"
    tertiary: "#882800"
    on-tertiary: "#FFFFFF"
    tertiary-container: "#FFD4C7"
    on-tertiary-container: "#5D1900"
    error: "#BA1A1A"
    on-error: "#FFFFFF"
    error-container: "#FFDAD6"
    on-error-container: "#93000A"
    background: "#FFFFFF"
    on-background: "#131722"
    surface: "#FFFFFF"
    surface-dim: "#F0F3FA"
    surface-bright: "#FFFFFF"
    surface-container-lowest: "#FFFFFF"
    surface-container-low: "#F8F9FD"
    surface-container: "#F0F3FA"
    surface-container-high: "#E8ECF5"
    surface-container-highest: "#E0E3EB"
    on-surface: "#131722"
    surface-variant: "#F0F3FA"
    on-surface-variant: "#5D606B"
    outline: "#787B86"
    outline-variant: "#E0E3EB"
    inverse-surface: "#1E222D"
    inverse-on-surface: "#F0F3FA"
    inverse-primary: "#B7C4FF"
    shadow: "#000000"
    scrim: "#000000"
  dark:
    primary: "#B7C4FF"
    on-primary: "#002681"
    primary-container: "#1E53E5"
    on-primary-container: "#D6DCFF"
    secondary: "#B7C4FF"
    on-secondary: "#1A2C68"
    secondary-container: "#354582"
    on-secondary-container: "#A5B5FA"
    tertiary: "#FFB59D"
    on-tertiary: "#5D1900"
    tertiary-container: "#B13700"
    on-tertiary-container: "#FFD4C7"
    error: "#FFB4AB"
    on-error: "#690005"
    error-container: "#93000A"
    on-error-container: "#FFDAD6"
    background: "#131722"
    on-background: "#E2E1EE"
    surface: "#131722"
    surface-dim: "#131722"
    surface-bright: "#2A2E39"
    surface-container-lowest: "#0C0E16"
    surface-container-low: "#1E222D"
    surface-container: "#242834"
    surface-container-high: "#2A2E39"
    surface-container-highest: "#363A45"
    on-surface: "#E2E1EE"
    surface-variant: "#2A2E39"
    on-surface-variant: "#B2B5BE"
    outline: "#787B86"
    outline-variant: "#363A45"
    inverse-surface: "#E2E1EE"
    inverse-on-surface: "#131722"
    inverse-primary: "#174FE2"
    shadow: "#000000"
    scrim: "#000000"
```

## Typography

見出しには幾何学的でシャープな **Space Grotesk**、UI本文には視認性に優れた **Geist**、すべての株価・騰落率・銘柄コード・スコア・時刻には等幅の **Geist Mono**（`tabular-nums`併用）を使用します。日本語テキストはシステムのゴシック体へ自然にフォールバックし、英数字と和文が混在する金融テーブルでも縦の桁揃えが崩れません。

```yaml
typography:
  headline-lg:
    fontFamily: "Space Grotesk"
    fontSize: 28px
    fontWeight: 700
    lineHeight: 34px
    letterSpacing: -0.4px
  headline-lg-mobile:
    fontFamily: "Space Grotesk"
    fontSize: 22px
    fontWeight: 700
    lineHeight: 28px
    letterSpacing: -0.25px
  headline-md:
    fontFamily: "Space Grotesk"
    fontSize: 20px
    fontWeight: 600
    lineHeight: 26px
    letterSpacing: -0.2px
  headline-sm:
    fontFamily: "Space Grotesk"
    fontSize: 16px
    fontWeight: 600
    lineHeight: 22px
    letterSpacing: -0.1px
  title-md:
    fontFamily: "Geist"
    fontSize: 15px
    fontWeight: 600
    lineHeight: 20px
    letterSpacing: 0px
  body-md:
    fontFamily: "Geist"
    fontSize: 14px
    fontWeight: 400
    lineHeight: 20px
    letterSpacing: 0px
  body-sm:
    fontFamily: "Geist"
    fontSize: 13px
    fontWeight: 400
    lineHeight: 18px
    letterSpacing: 0px
  label-lg:
    fontFamily: "Geist"
    fontSize: 13px
    fontWeight: 600
    lineHeight: 18px
    letterSpacing: 0.1px
  label-md:
    fontFamily: "Geist"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0.15px
  label-sm:
    fontFamily: "Geist"
    fontSize: 11px
    fontWeight: 500
    lineHeight: 14px
    letterSpacing: 0.2px
  mono-lg:
    fontFamily: "Geist Mono"
    fontSize: 24px
    fontWeight: 600
    lineHeight: 30px
    letterSpacing: -0.3px
  mono-md:
    fontFamily: "Geist Mono"
    fontSize: 14px
    fontWeight: 500
    lineHeight: 20px
    letterSpacing: 0px
  mono-sm:
    fontFamily: "Geist Mono"
    fontSize: 12px
    fontWeight: 500
    lineHeight: 16px
    letterSpacing: 0px
```

## Layout & Spacing

4pxを基本単位（8pxのグリッドリズム）とした高密度かつ整然としたレイアウトを採用します。デスクトップ（1280px以上）では最大幅1440pxのフルワイド・ワークスペースに候補一覧テーブルと保有ポジション、3枚の手法カードを配置し、銘柄チャート画面では左側に日足ローソク足＋出来高チャート、右側に固定幅（320px〜340px）の銘柄詳細・執行パネルを分割配置します。モバイル（390px前後）ではテーブルを視認性の高いカード型リストまたは横スクロール可能な固定列レイアウトへ切り替え、右パネルはチャート直下にスタックします。

```yaml
spacing:
  gutter-xs: 4px
  gutter-sm: 8px
  gutter-md: 12px
  gutter-lg: 16px
  gutter-xl: 24px
  section: 24px
  page-margin: 20px
```

## Elevation & Depth

TradingView風のフラットな **Low-contrast outlines（1pxの極細罫線）** を採用します。ドロップシャドウは原則使用せず、背景色（`#FFFFFF`）とサーフェスコンテナ（`#F8F9FD` / `#F0F3FA`）の微妙なトーン差、および `1px solid #E0E3EB` の境界線のみでパネル・テーブル行・カードを区切ります。ホバー時のみ背景色を `surface-container-low` へ変化させてインタラクションを伝えます。

## Shapes

情報密度の高い金融UIに適した、引き締まった小さめの角丸（`4px`〜`8px`）を基調とします。手法バッジやステータスチップもピル型（`full`）またはコンパクトな角丸（`4px`）で統一し、視線のノイズを抑えます。

```yaml
rounded:
  xs: 2px
  sm: 4px
  DEFAULT: 6px
  md: 8px
  lg: 12px
  full: 9999px
```

## Motion & Micro-interaction

トレーディング端末として即応性を重視し、トランジションは極めて短く（`100ms`前後）抑えます。テーブル行のホバーやタブ切り替え、銘柄選択時のハイライトのみが滑らかに反応し、常時ループするアニメーションや装飾的な動きは一切使用しません。

```yaml
motion:
  state-change:
    duration: 100ms
    delay: 0ms
    timingFunction: ease-out
  surface-enter:
    duration: 180ms
    delay: 0ms
    timingFunction: cubic-bezier(0.2, 0, 0, 1)
  surface-exit:
    duration: 120ms
    delay: 0ms
    timingFunction: cubic-bezier(0.3, 0, 1, 1)
```

## Voice & Content Strategy

UIテキストはすべて簡潔で正確な **日本語** で記述し、会社名は銘柄コードとセットで省略せず必ず表示します。

- **トーン**: 客観的、簡潔、プロフェッショナル。煽り表現や曖昧な修飾語を排し、事実と数値のみを提示します。
- **用語の統一**: 手法名は「B5」「一目」「残差」で統一し、根拠指標は「直近20日下落率」「利確儀式」「残差スコア」の名称をそのまま使用します。
- **数値フォーマット**: 株価は3桁カンマ区切り（例: `2,485`）、比率は符号付き小数第1〜2位（例: `+4.25%` / `-8.40%`）、日付は `YYYY/MM/DD`、時刻は `HH:MM`（24時間表記）で統一し、すべての数値に等幅フォントと `tabular-nums` を適用します。

## Components

Component implementations live as individual HTML sticker sheet files in
`components/`. Each file contains the canonical, styled HTML components with
`<!-- COMPONENT: name -->` comment markers. Read each file before use.

- **Badge** → `@components/badge.html` — `badge-numeric`, `badge-dot`
- **Button** → `@components/button.html` — `button-primary`, `button-icon`, `button-with-icon`
- **Card** → `@components/card.html` — `card-elevated`, `card-action`, `card-interactive`, `card-interactive-2`
- **Table** → `@components/table.html` — `table-standard`, `table-interactive`, `table-selectable`
- **Typography** → `@components/typography.html` — `typography-display`, `typography-body`, `typography-label`
