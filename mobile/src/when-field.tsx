import DateTimePicker, { DateTimePickerAndroid } from "@react-native-community/datetimepicker"
import { Platform, View } from "react-native"
import { when } from "@shared/time"
import { Button, T, useTheme } from "./ui"

/** Date and time in one field, using each platform's own picker. */
export function WhenField({ label, value, onChange, optional }: { label: string; value: Date | null; onChange: (value: Date | null) => void; optional?: boolean }) {
  const theme = useTheme()
  const start = value ?? new Date(Date.now() + 3600000)
  const openAndroid = () => DateTimePickerAndroid.open({
    value: start, mode: "date",
    onChange: (event, date) => {
      if (event.type !== "set" || !date) return
      DateTimePickerAndroid.open({
        value: start, mode: "time",
        onChange: (e, time) => {
          if (e.type !== "set" || !time) return
          const chosen = new Date(date)
          chosen.setHours(time.getHours(), time.getMinutes(), 0, 0)
          onChange(chosen)
        },
      })
    },
  })
  return (
    <View style={{ gap: 6 }}>
      <T weight="strong">{label}</T>
      {Platform.OS === "ios" && value
        ? <DateTimePicker value={value} mode="datetime" accentColor={theme.accent} onChange={(_, date) => { if (date) onChange(date) }} style={{ alignSelf: "flex-start" }} />
        : <Button kind="plain" icon="calendar-outline" label={value ? when(value.toISOString()) : "Choose a time"} onPress={Platform.OS === "ios" ? () => onChange(start) : openAndroid} />}
      {optional && value && <Button kind="plain" label="Remove the time" onPress={() => onChange(null)} />}
    </View>
  )
}
