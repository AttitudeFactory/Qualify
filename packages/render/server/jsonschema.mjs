// A small JSON Schema checker for the subset pydantic emits (`model_json_schema()`), so the
// render can re-validate a brand style against the SAME exported schema Python validated it
// with (ADR 52 §2.3.2, `brand_still`) without a new dependency. Supported keywords: $ref
// (local `#/$defs/...`), anyOf, type, const, enum, pattern, minimum, maximum, minLength,
// maxLength, items, prefixItems, minItems, maxItems, properties, required,
// additionalProperties, propertyNames. Annotations (title, description, default) are ignored.
// An unknown keyword throws: a schema this file cannot fully check must not pass silently.

const KNOWN = new Set([
  '$ref', '$defs', 'anyOf', 'type', 'const', 'enum', 'pattern', 'minimum', 'maximum', 'minLength',
  'maxLength', 'items', 'prefixItems', 'minItems', 'maxItems', 'properties', 'required',
  'additionalProperties', 'propertyNames', 'title', 'description', 'default',
]);

const isObj = (v) => v !== null && typeof v === 'object' && !Array.isArray(v);

const typeOk = (type, v) => {
  switch (type) {
    case 'string':
      return typeof v === 'string';
    case 'integer':
      return typeof v === 'number' && Number.isInteger(v);
    case 'number':
      return typeof v === 'number' && Number.isFinite(v);
    case 'boolean':
      return typeof v === 'boolean';
    case 'null':
      return v === null;
    case 'object':
      return isObj(v);
    case 'array':
      return Array.isArray(v);
    default:
      throw new Error(`jsonschema: unsupported type '${type}'`);
  }
};

const show = (v) => {
  const s = JSON.stringify(v);
  return s === undefined ? String(v) : s.length > 40 ? `${s.slice(0, 40)}…` : s;
};

/**
 * @param {object} root the whole schema (holds `$defs`)
 * @returns {(value: unknown, where?: string) => string[]} problems, empty = valid
 */
export const compileSchema = (root) => {
  const patterns = new Map();
  const regex = (p) => {
    if (!patterns.has(p)) patterns.set(p, new RegExp(p, 'u'));
    return patterns.get(p);
  };
  const deref = (ref) => {
    const m = /^#\/\$defs\/(.+)$/.exec(ref);
    const target = m ? root.$defs?.[m[1]] : undefined;
    if (!target) throw new Error(`jsonschema: unresolvable $ref '${ref}'`);
    return target;
  };

  const check = (schema, v, where, out) => {
    if (schema === true) return;
    if (schema === false) {
      out.push(`${where}: not allowed`);
      return;
    }
    for (const k of Object.keys(schema)) {
      if (!KNOWN.has(k)) throw new Error(`jsonschema: unsupported keyword '${k}' at ${where}`);
    }
    if (schema.$ref) {
      check(deref(schema.$ref), v, where, out);
    }
    if (schema.anyOf) {
      const branches = schema.anyOf.map((s) => {
        const o = [];
        check(s, v, where, o);
        return o;
      });
      if (!branches.some((o) => o.length === 0)) {
        // the branch with the fewest problems is the most likely intent
        const best = branches.reduce((a, b) => (b.length < a.length ? b : a));
        out.push(...(best.length ? best : [`${where}: matches none of the allowed shapes`]));
      }
    }
    if (schema.type !== undefined) {
      const types = Array.isArray(schema.type) ? schema.type : [schema.type];
      if (!types.some((t) => typeOk(t, v))) {
        out.push(`${where}: expected ${types.join(' or ')} (got ${show(v)})`);
        return;
      }
    }
    if ('const' in schema && v !== schema.const) out.push(`${where}: must be ${show(schema.const)}`);
    if (schema.enum && !schema.enum.includes(v)) {
      out.push(`${where}: ${show(v)} is not one of ${schema.enum.map(show).join(', ')}`);
    }
    if (typeof v === 'string') {
      const n = [...v].length; // code points, as Python's len()
      if (schema.minLength !== undefined && n < schema.minLength) out.push(`${where}: shorter than ${schema.minLength}`);
      if (schema.maxLength !== undefined && n > schema.maxLength) out.push(`${where}: ${n} chars exceeds max ${schema.maxLength}`);
      if (schema.pattern !== undefined && !regex(schema.pattern).test(v)) out.push(`${where}: ${show(v)} does not match ${schema.pattern}`);
    }
    if (typeof v === 'number') {
      if (schema.minimum !== undefined && v < schema.minimum) out.push(`${where}: ${v} below minimum ${schema.minimum}`);
      if (schema.maximum !== undefined && v > schema.maximum) out.push(`${where}: ${v} above maximum ${schema.maximum}`);
    }
    if (Array.isArray(v)) {
      if (schema.minItems !== undefined && v.length < schema.minItems) out.push(`${where}: ${v.length} items, min ${schema.minItems}`);
      if (schema.maxItems !== undefined && v.length > schema.maxItems) out.push(`${where}: ${v.length} items, max ${schema.maxItems}`);
      const prefix = schema.prefixItems ?? [];
      prefix.forEach((s, i) => {
        if (i < v.length) check(s, v[i], `${where}[${i}]`, out);
      });
      if (schema.items !== undefined) {
        for (let i = prefix.length; i < v.length; i++) check(schema.items, v[i], `${where}[${i}]`, out);
      }
    }
    if (isObj(v)) {
      const props = schema.properties ?? {};
      for (const key of schema.required ?? []) {
        if (!(key in v)) out.push(`${where}.${key}: required`);
      }
      for (const [key, value] of Object.entries(v)) {
        if (schema.propertyNames) check(schema.propertyNames, key, `${where} key '${key}'`, out);
        if (key in props) check(props[key], value, `${where}.${key}`, out);
        else if (schema.additionalProperties === false) out.push(`${where}.${key}: unknown field`);
        else if (isObj(schema.additionalProperties)) check(schema.additionalProperties, value, `${where}.${key}`, out);
      }
    }
  };

  return (value, where = '$') => {
    const out = [];
    check(root, value, where, out);
    return out;
  };
};
