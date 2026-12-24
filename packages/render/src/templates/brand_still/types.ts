// The brand style a `brand_still` composition draws (schema `ported_v0`) — TypeScript mirror of
// packages/creative/src/qualify_creative/brand_system/ported_v0.py, the single source. The server
// validates the props against the exported JSON schema before Chromium opens (422,
// server/brand-still.mjs); these types only describe that shape.

export type ColorRole =
  | 'background'
  | 'background_alt'
  | 'surface'
  | 'on_surface'
  | 'ink'
  | 'accent'
  | 'on_accent'
  | 'shadow'
  | 'pop';

export type Format = '4:5' | '1:1' | '9:16';
/** A role of the system, or a literal #RRGGBB / #RRGGBBAA. */
export type ColorRef = ColorRole | string;

export type TypeFace = {
  family: string;
  weight: number;
  letter_spacing_em?: number;
  line_height?: number;
  uppercase?: boolean;
  src?: string | null;
};

export type BackgroundLayer = {
  kind: 'rays' | 'rings' | 'dots' | 'stripes' | 'grid' | 'waves' | 'pattern_image' | 'blobs' | 'grain' | 'confetti';
  color?: ColorRef;
  opacity?: number;
  scale?: number;
  angle_deg?: number;
  center?: [number, number];
  image?: string | null;
};

export type Background = {base?: 'solid' | 'radial' | 'linear'; layers?: BackgroundLayer[]};

export type FlagShape = 'pennant' | 'double' | 'arrow' | 'rect';

export type StackItem = {
  type: 'tag' | 'headline' | 'body' | 'price' | 'flag' | 'note' | 'chips';
  slot?: string | null;
  text?: string | null;
  size?: number;
  size_with?: {slot: string; size: number} | null;
  max_chars?: number | null;
  grow_to?: number | null;
  space_before?: number;
  shape?: FlagShape | null;
  small_em?: number;
  ref_below?: boolean;
  line_height?: number | null;
};

export type VeilStop = {color: ColorRef; alpha: number; at: number};

export type Block = {
  type:
    | 'photo'
    | 'logo'
    | 'product'
    | 'stamp'
    | 'text_stack'
    | 'ticker'
    | 'info_list'
    | 'icon_feature'
    | 'sparkle'
    | 'glow'
    | 'sun';
  box: [number, number, number, number];
  wide_logo_box?: [number, number, number, number] | null;
  tall_logo_box?: [number, number, number, number] | null;
  alone_box?: [number, number, number, number] | null;
  no_price_box?: [number, number, number, number] | null;
  no_text_box?: [number, number, number, number] | null;
  wide_photo_box?: [number, number, number, number] | null;
  align?: 'left' | 'center' | 'right';
  valign?: 'top' | 'center' | 'bottom';
  rotate_deg?: number;
  z?: number;
  slot?: string | null;
  text?: string | null;
  items?: StackItem[];
  icon?: 'clock' | 'pin' | 'card' | 'chat' | 'bag' | 'star' | 'heart' | null;
  fade?: 'none' | 'bottom' | 'full';
  mirror?: boolean;
  focus?: [number, number];
  zoom?: number | null;
  veil?: VeilStop[];
  saturate?: number;
  contrast?: number;
  framed?: boolean;
  text_over?: boolean;
  /** text_stack: it goes up to the text over it. product: it grows into what its texts left. */
  rise?: boolean;
  fill?: boolean;
  colors?: ColorRef[];
};

export type Recipe = {format: Format; background?: Background | null; blocks: Block[]};

type Fill = {fill?: ColorRef; ink?: ColorRef};

export type Components = {
  body?: {strong_color?: ColorRef; strong_uppercase?: boolean; chip_fill?: ColorRef; chip_ink?: ColorRef};
  tag?: Fill & {variant?: 'tilted_block' | 'pill' | 'outline' | 'underline' | 'plain'};
  headline?: {
    variant?: 'two_tone_stacked' | 'single_color' | 'outline_second' | 'highlight_second';
    split?: 'first_word' | 'last_word' | 'none';
    first_color?: ColorRef;
    second_color?: ColorRef;
    shadow?: boolean;
  };
  price?: Fill & {variant?: 'flag' | 'badge' | 'circle' | 'ticket' | 'plain'; show_code?: boolean};
  stamp?: Fill & {variant?: 'circle_ring' | 'starburst' | 'scallop' | 'none'; ring?: ColorRef};
  ticker?: Fill & {enabled?: boolean; separator?: string};
  product_frame?: {variant?: 'cutout_glow' | 'cutout_sun' | 'disc' | 'arch' | 'rounded' | 'blob'; ring?: ColorRef; glow?: ColorRef};
  info_card?: Fill & {variant?: 'card' | 'chip' | 'outline' | 'plain'};
  logo?: {variant?: 'plain' | 'on_badge'; badge?: ColorRef};
  sparkle?: {enabled?: boolean; glyph?: string; color?: ColorRef};
};

export type BrandVisualSystem = {
  schema_version: 0;
  id: string;
  version: number;
  parent_version?: number | null;
  brand: string;
  name: string;
  style_family: string;
  rationale: string;
  provenance: {source: string; model?: string | null; prompt_version?: string | null; created_at: string};
  colors: Record<ColorRole, string> & {background_edge?: string | null; shadow_deep?: string | null};
  typography: {display: TypeFace; body: TypeFace; label: TypeFace};
  background: Background;
  shapes?: {radius_px?: number; tilt_deg?: number; shadow?: 'hard' | 'soft' | 'none'; shadow_offset_px?: number; stroke_px?: number};
  components?: Components;
  tone: {voice: string; exclamations?: boolean};
  /** Drawing rules the style opted into; absent (every ported style) = none. */
  legibility?: {
    min_text_px?: number;
    logo_backing?: boolean;
    contain_cutout?: boolean;
    whole_photo?: boolean;
    contain_logo?: boolean;
    balance_title?: boolean;
    title_lines?: number;
    min_title_px?: number;
    clean_title_shadow?: boolean;
    flat_dark_text?: boolean;
    outline_min_px?: number;
    outline_min_contrast?: number;
    min_body_px?: number;
    min_code_px?: number;
    digit_air?: number;
    clean_ground?: boolean;
    quiet_dots?: boolean;
    logo_ink?: boolean;
    clean_price?: boolean;
    clean_frame?: boolean;
  } | null;
  recipes: Record<string, Recipe>;
};

/** Slot data: the owner's own content. Free-form; recipes point into it with dotted paths. */
export type Content = Record<string, unknown>;

/** One bundled weight: the weight drawn and its files under public/, one per subset
 * (server/brand-still.mjs fontPlan). */
export type BundledWeight = {weight: number; files: {file: string; unicodeRange: string}[]};
/** How the server decided each role is drawn: bundled files by wanted weight, or the brand's file. */
export type FacePlan = {family: string; src?: string; weights: Record<string, BundledWeight>};

export type BrandStillMeta = {
  templateId?: string;
  version?: number;
  port?: string;
  /** `bundled` (production: only files in the image) or `google` (local authoring). */
  fontSource?: 'bundled' | 'google';
  fonts?: Record<'display' | 'body' | 'label', FacePlan>;
  engineRevision?: number;
};

export type BrandStillProps = {
  meta?: BrandStillMeta;
  system: BrandVisualSystem;
  recipe: string;
  content: Content;
};
