//go:build !linux

package main

import (
	"context"
	"errors"
	"net"
)

func listenNetworkTransition(_ context.Context, _ string) (net.Listener, error) {
	return nil, errors.New("a transição de endereço de gestão exige Linux")
}
