function SL_display(value)
    local text = tostring(value)
    self.setGMNotes(text)
    if #(self.getButtons() or {}) > 0 then
        self.editButton({index=0, label=text})
    else
        self.createButton({click_function="SL_counter_label", function_owner=self, label=text,
            position={0,0.15,0}, width=0, height=0, font_size=240, font_color={1,1,1}})
    end
end

function SL_counter_label() end
