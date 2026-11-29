package main

import (
	"encoding/csv"
	"errors"
	"fmt"
	"io"
	"slices"
	"strconv"
	"strings"
)

const maxTariffCSVBytes = 64 << 10

func importTariffCSV(profile map[string]any, input string) error {
	if len(input) > maxTariffCSVBytes {
		return errors.New("tariff CSV exceeds 64 KiB")
	}
	columns := []string{"route_group", "trunk", "prefix", "valid_from", "valid_until", "cost_micros_per_minute"}
	reader := csv.NewReader(strings.NewReader(strings.TrimPrefix(input, "\ufeff")))
	reader.FieldsPerRecord = len(columns)
	header, err := reader.Read()
	if err != nil || !slices.Equal(header, columns) {
		return errors.New("invalid tariff CSV header")
	}
	groups, _ := profile["route_groups"].(map[string]any)
	rows := 0
	for {
		row, err := reader.Read()
		if errors.Is(err, io.EOF) {
			break
		}
		rows++
		if err != nil {
			return fmt.Errorf("invalid tariff CSV record %d", rows)
		}
		line, _ := reader.FieldPos(0)
		group, _ := groups[row[0]].(map[string]any)
		members, _ := group["members"].([]any)
		index := slices.IndexFunc(members, func(value any) bool {
			member, _ := value.(map[string]any)
			return member["trunk"] == row[1]
		})
		if index < 0 {
			return fmt.Errorf("tariff CSV line %d references an unknown group member", line)
		}
		cost, err := strconv.ParseUint(row[5], 10, 64)
		if err != nil || cost > 1_000_000_000_000 {
			return fmt.Errorf("tariff CSV line %d has an invalid cost", line)
		}
		member := members[index].(map[string]any)
		current, hasTariffs := member["tariffs"]
		tariffs, valid := current.([]any)
		if hasTariffs && !valid {
			return fmt.Errorf("tariff CSV line %d references a member with invalid tariffs", line)
		}
		member["tariffs"] = append(tariffs, map[string]any{
			"prefix": row[2], "valid_from": row[3], "valid_until": row[4], "cost_micros_per_minute": cost,
		})
	}
	if rows == 0 {
		return errors.New("tariff CSV has no records")
	}
	return nil
}
