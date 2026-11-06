local badge_glyph = { ok = "✓ ", warn = "◐ ", bad = "✗ ", info = "↺ ", mute = "" }
local callout_glyph = { note = "ℹ ", warn = "⚠ ", bad = "✗ ", ok = "✓ " }

local function has(el, cls)
  return el.classes and el.classes:includes(cls)
end

function Span(el)
  for cls, glyph in pairs(badge_glyph) do
    if has(el, cls) then
      return pandoc.Code(glyph .. pandoc.utils.stringify(el.content))
    end
  end
  return el.content
end

local function stats_table(div)
  local rows = {}
  for _, block in ipairs(div.content) do
    if block.t == "DefinitionList" then
      for _, item in ipairs(block.content) do
        local term, defs = item[1], item[2]
        local cells = { { pandoc.Plain(term) } }
        for i = 1, 2 do
          cells[#cells + 1] = defs[i] and pandoc.utils.blocks_to_inlines(defs[i]) or {}
          cells[#cells] = { pandoc.Plain(cells[#cells]) }
        end
        rows[#rows + 1] = cells
      end
    end
  end
  local header = {
    { pandoc.Plain("Stat") }, { pandoc.Plain("Measure") }, { pandoc.Plain("Note") },
  }
  local simple = pandoc.SimpleTable(
    {}, { "AlignRight", "AlignLeft", "AlignLeft" }, { 0, 0, 0 }, header, rows
  )
  return pandoc.utils.from_simple_table(simple)
end

function Div(el)
  if has(el, "stats") then
    return stats_table(el)
  end
  for cls, glyph in pairs(callout_glyph) do
    if has(el, cls) then
      local first = el.content[1]
      if first and first.t == "Para" and #first.content == 1 and first.content[1].t == "Strong" then
        first.content[1].content:insert(1, pandoc.Str(glyph))
      elseif glyph ~= "" then
        el.content:insert(1, pandoc.Para({ pandoc.Strong({ pandoc.Str(glyph) }) }))
      end
      return pandoc.BlockQuote(el.content)
    end
  end
  return el.content
end
