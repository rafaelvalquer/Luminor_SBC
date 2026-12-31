//go:build !linux

package sipsessions

import (
	"context"
	"errors"
)

var ErrCursorExpired = errors.New("SIP inventory cursor expired")

type Reader struct{}

func NewReader() *Reader { return &Reader{} }

func (*Reader) ReadPage(context.Context, Query) (Page, error) {
	return Page{}, errors.New("SIP inventory is available only on Linux")
}
