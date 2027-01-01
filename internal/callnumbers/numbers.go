package callnumbers

// Normalize accepts a received or searched number without interpreting a
// country code or rewriting zeros. SIP identities that aren't numbers stay absent.
func Normalize(input string) (string, bool) {
	if len(input) > 80 {
		return "", false
	}
	var canonical [21]byte
	size, digits := 0, 0
	for i := 0; i < len(input); i++ {
		ch := input[i]
		switch {
		case ch >= '0' && ch <= '9':
			if digits == 20 {
				return "", false
			}
			digits++
		case ch == '+' && size == 0:
		case ch == ' ' || ch == '(' || ch == ')' || ch == '-':
			continue
		default:
			return "", false
		}
		canonical[size] = ch
		size++
	}
	if digits == 0 {
		return "", false
	}
	return string(canonical[:size]), true
}
