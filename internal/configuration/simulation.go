package configuration

const MaxSIPPreviewBytes = 65535
const MaxRoutingNumberBytes = 40
const MaxSIPPreviewJSON = 18*MaxSIPPreviewBytes + 32768

// HeaderSimulationInput sends the exact stored profile bytes to the Node Agent.
type HeaderSimulationInput struct {
	Profile []byte `json:"profile"`
	Message string `json:"message"`
}
